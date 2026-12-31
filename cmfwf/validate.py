"""Watch 3 Pro / Watch Pro 2 safety and integrity validation.

Checks enforced (derived from `fmctools/fmc` `budget.ts` + `bin.ts` and
`fmctools/cmf-watch-utils` `wfdl.py` / `watchface.md`):
  1. Binary header == footer (36 bytes), header/tree raw CRC32, resources raw CRC32.
  2. Total package size <= 32 MiB; TLV tree <= 65,535 bytes.
  3. Every LZ4-backed resource strictly passes `LZ4_decompress_safe` end-of-block
     rules (`LAST_LITERALS >= 5` and no match starting in last 12 bytes for >= 13 B).
  4. Every image side <= 480 px (strict default; factory max is 470 px; `--allow-oversize`
     raises the hard cap to FMC's 580 px with a warning).
  5. AOD screen (`0x22`), if present, MUST contain a `0x28` preview thumbnail
     (missing AOD preview has caused boot-loops on Watch 3 Pro).
  6. Watch 3 Pro `ResFbHeap` decoded RAM budget <= 5,000,000 bytes (5.0 MB) per screen,
     counting the largest frame of each shown reference (excluding `0x28` preview).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .lz4_codec import LZ4Error, validate_block
from .pixels import (
    CF_A4,
    CF_A8,
    CF_BGRA8888,
    CF_ETC2_RGBA8,
    CF_JPEG,
    CF_RGB565,
    CF_RGB565_A8,
    decoded_ram_bytes,
    expected_raw_size,
)
from .sources import CONTAINER_TAGS, TAG_AOD, TAG_MAIN, TAG_PREVIEW, TAG_STRUCT
from .wfdl import Face, Resource, parse_bin

MAX_PACKAGE_BYTES = 32 * 1024 * 1024  # 32 MiB (fwkit limit)
SAFE_IMAGE_SIDE = 470  # Factory face max (panel is 466x466)
STRICT_MAX_IMAGE_SIDE = 480  # fwkit hard cap
FMC_MAX_IMAGE_SIDE = 580  # FMC hard cap (with user confirmation)
WATCH_3_PRO_SCREEN_BUDGET = 5_000_000  # 5.0 MB ResFbHeap decoded RAM budget

MEASURED_CFS: frozenset[int] = frozenset(
    {CF_JPEG, CF_RGB565, CF_RGB565_A8, CF_A4, CF_A8, CF_BGRA8888, CF_ETC2_RGBA8}
)


@dataclass
class ScreenBudgetInfo:
    screen_tag: int
    screen_name: str
    decoded_bytes: int
    shown_resource_count: int
    within_budget: bool


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    screen_budgets: list[ScreenBudgetInfo] = field(default_factory=list)
    package_bytes: int = 0
    resource_count: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


def shown_resources(screen: dict[str, Any], resources: list[Resource]) -> set[int]:
    """Return resource indices counted toward live screen RAM (largest frame per ref)."""
    shown: set[int] = set()

    def walk(node: dict[str, Any]) -> None:
        if node.get("tag") == TAG_PREVIEW:
            return
        imgs = node.get("images")
        if imgs:
            best = max(
                imgs,
                key=lambda i: decoded_ram_bytes(resources[i].cf, resources[i].w, resources[i].h),
            )
            shown.add(best)
        for sub in node.get("subs", []):
            walk(sub)

    walk(screen)
    return shown


def is_measurable(face: Face) -> bool:
    """Return True iff every shown layer/resource on every screen can be measured."""

    def ok(node: dict[str, Any], top: bool) -> bool:
        tag = node.get("tag")
        if tag == TAG_PREVIEW:
            return True
        if "images" in node:
            return all(face.resources[i].cf in MEASURED_CFS for i in node["images"])
        if tag == TAG_STRUCT:
            if "hex" in node:
                return False
            tail = node.get("tail", "")
            if tail and any(c != "0" for c in tail):
                return False
        if "hex" in node and (top or tag in CONTAINER_TAGS):
            return False
        return all(ok(sub, False) for sub in node.get("subs", []))

    return all(ok(s, True) for s in face.screens)


def validate_face(
    face: Face,
    *,
    package_bytes: int = 0,
    device: str = "watch_3_pro",
    allow_oversize: bool = False,
) -> ValidationReport:
    """Validate a parsed `Face` against firmware and Watch 3 Pro safety constraints."""
    report = ValidationReport(
        package_bytes=package_bytes,
        resource_count=len(face.resources),
    )

    if package_bytes > MAX_PACKAGE_BYTES:
        report.errors.append(
            f"Package size {package_bytes:,} bytes exceeds 32 MiB limit ({MAX_PACKAGE_BYTES:,} bytes)"
        )

    hard_side_limit = FMC_MAX_IMAGE_SIDE if allow_oversize else STRICT_MAX_IMAGE_SIDE

    for idx, r in enumerate(face.resources):
        if r.w <= 0 or r.h <= 0:
            report.errors.append(f"Resource [{idx}] has invalid dimensions {r.w}x{r.h}")
            continue
        if r.w > hard_side_limit or r.h > hard_side_limit:
            report.errors.append(
                f"Resource [{idx}] is {r.w}x{r.h} px, exceeding max side {hard_side_limit} px"
            )
        elif r.w > SAFE_IMAGE_SIDE or r.h > SAFE_IMAGE_SIDE:
            report.warnings.append(
                f"Resource [{idx}] is {r.w}x{r.h} px (larger than factory safe limit {SAFE_IMAGE_SIDE} px)"
            )

        want = expected_raw_size(r.cf, r.w, r.h)
        if want is not None:
            try:
                validate_block(r.data, want)
            except LZ4Error as exc:
                report.errors.append(f"Resource [{idx}] ({r.w}x{r.h} cf={r.cf}) LZ4 error: {exc}")

    # AOD preview thumbnail check (prevents Watch 3 Pro AOD boot-loop)
    for screen in face.screens:
        stag = screen.get("tag")
        if stag == TAG_AOD:
            has_preview = any(sub.get("tag") == TAG_PREVIEW for sub in screen.get("subs", []))
            if not has_preview:
                report.errors.append(
                    "AOD screen (0x22) has no preview thumbnail (0x28); Watch 3 Pro can boot-loop without it"
                )

    # Validate ref tails (range, consecutiveness, u16 block overflow on multi-frame 0x61/0x71)
    def check_refs(node: dict[str, Any]) -> None:
        imgs = node.get("images")
        if imgs is not None:
            ref_type = node.get("refType")
            for i in imgs:
                if i < 0 or i >= len(face.resources):
                    report.errors.append(f"Node tag=0x{node['tag']:02x} references invalid resource {i}")
            if ref_type in (0x61, 0x71):
                for k in range(1, len(imgs)):
                    if imgs[k] != imgs[k - 1] + 1:
                        report.errors.append(
                            f"Node tag=0x{node['tag']:02x} refType=0x{ref_type:02x} has non-consecutive frames {imgs}"
                        )
                        break
                for i in imgs[:-1]:
                    if 0 <= i < len(face.resources) and len(face.resources[i].data) + 8 > 0xFFFF:
                        report.errors.append(
                            f"Node tag=0x{node['tag']:02x} multi-frame refType=0x{ref_type:02x} "
                            f"resource [{i}] block size exceeds u16 (use refType 0x01)"
                        )
        for sub in node.get("subs", []):
            check_refs(sub)

    for s in face.screens:
        check_refs(s)

    # Watch 3 Pro ResFbHeap decoded RAM budget check
    measurable = is_measurable(face)
    if device == "watch_3_pro" and not measurable:
        report.errors.append(
            "Watch face contains unmeasurable layers/formats; cannot verify Watch 3 Pro 5.0 MB RAM budget"
        )

    for screen in face.screens:
        stag = screen.get("tag")
        sname = "main" if stag == TAG_MAIN else ("aod" if stag == TAG_AOD else f"0x{stag:02x}")
        shown = shown_resources(screen, face.resources)
        used = sum(
            decoded_ram_bytes(face.resources[i].cf, face.resources[i].w, face.resources[i].h)
            for i in shown
            if 0 <= i < len(face.resources)
        )
        within = used <= WATCH_3_PRO_SCREEN_BUDGET
        report.screen_budgets.append(
            ScreenBudgetInfo(
                screen_tag=stag,
                screen_name=sname,
                decoded_bytes=used,
                shown_resource_count=len(shown),
                within_budget=within,
            )
        )
        if device == "watch_3_pro" and not within:
            report.errors.append(
                f"Screen '{sname}' requires {used / 1e6:.2f} MB decoded RAM, "
                f"exceeding Watch 3 Pro safe budget ({WATCH_3_PRO_SCREEN_BUDGET / 1e6:.2f} MB)"
            )

    return report


def validate_bin(
    data: bytes | bytearray,
    *,
    device: str = "watch_3_pro",
    allow_oversize: bool = False,
) -> ValidationReport:
    """Parse and validate a raw `.bin` watch face package."""
    try:
        face = parse_bin(data)
    except Exception as exc:
        return ValidationReport(errors=[f"Binary parse/CRC error: {exc}"], package_bytes=len(data))
    return validate_face(
        face,
        package_bytes=len(data),
        device=device,
        allow_oversize=allow_oversize,
    )
