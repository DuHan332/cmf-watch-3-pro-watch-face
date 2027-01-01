"""Command-line interface for the CMF Watch 3 Pro watch face toolchain (`cmfwf`)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from .pixels import CF_NAMES
from .preview import render_previews_to_dir
from .sources import DATA_SOURCE_NAMES, HAND_KINDS, SimState, TAG_NAME, TAG_NAMES
from .validate import WATCH_3_PRO_SCREEN_BUDGET, validate_bin, validate_face
from .wfdl import Face, load_face_from_dir, pack_from_dir, parse_bin, unpack_to_dir


def _parse_time(spec: str) -> tuple[int, int, float]:
    parts = spec.split(":")
    if len(parts) == 2:
        return int(parts[0]), int(parts[1]), 0.0
    if len(parts) == 3:
        return int(parts[0]), int(parts[1]), float(parts[2])
    raise argparse.ArgumentTypeError(f"Invalid --time value {spec!r}, expected HH:MM or HH:MM:SS")


def _print_tree(node: dict[str, Any], indent: int = 0) -> None:
    pad = "  " * indent
    tag = node["tag"]
    tname = TAG_NAMES.get(tag, f"0x{tag:02x}")
    if "text" in node:
        print(f"{pad}0x{tag:02x} {tname}: {node['text']!r}")
        return
    if "images" in node:
        imgs = node["images"]
        img_desc = f"[{imgs[0]}..{imgs[-1]}] ({len(imgs)})" if len(imgs) > 2 else str(imgs)
        if "x" in node:
            meta = bytes.fromhex(node["meta"])
            src_id = meta[9]
            max_v = meta[11] | (meta[12] << 8) | (meta[13] << 16)
            src_name = DATA_SOURCE_NAMES.get(src_id, f"0x{src_id:02x}")
            print(
                f"{pad}0x{tag:02x} {tname}: pos=({node['x']},{node['y']}) "
                f"src=0x{src_id:02x}({src_name}) max={max_v} "
                f"ref=0x{node['refType']:02x} res={img_desc}"
            )
        else:
            print(f"{pad}0x{tag:02x} {tname}: ref=0x{node['refType']:02x} res={img_desc}")
        return
    if "pivotX" in node:
        print(f"{pad}0x{tag:02x} {tname}: flag={node.get('flag', 0)} pivot=({node['pivotX']},{node['pivotY']})")
        return
    if "hex" in node:
        print(f"{pad}0x{tag:02x} {tname}: hex={node['hex']}")
        return
    print(f"{pad}0x{tag:02x} {tname}")
    for sub in node.get("subs", []):
        _print_tree(sub, indent + 1)


def _cmd_info(args: argparse.Namespace) -> int:
    src = Path(args.target)
    if src.is_file():
        raw = src.read_bytes()
        face = parse_bin(raw)
        report = validate_face(face, package_bytes=len(raw), device=args.device)
    else:
        face = load_face_from_dir(src)
        report = validate_face(face, package_bytes=0, device=args.device)

    print(f"Name       : {face.name} (version={face.version}, nameRaw={face.name_raw})")
    if report.package_bytes:
        print(f"File size  : {report.package_bytes:,} bytes ({report.package_bytes / 1024:.1f} KiB)")
    print(f"Resources  : {len(face.resources)}")
    print(f"Screens    : {len(face.screens)}")
    for sb in report.screen_budgets:
        pct = sb.decoded_bytes * 100.0 / WATCH_3_PRO_SCREEN_BUDGET
        status = "OK" if sb.within_budget else "OVER BUDGET"
        print(
            f"  - {sb.screen_name:4s} (0x{sb.screen_tag:02x}): "
            f"{sb.decoded_bytes / 1e6:.2f} MB / {WATCH_3_PRO_SCREEN_BUDGET / 1e6:.1f} MB "
            f"({pct:.1f}%, {sb.shown_resource_count} active refs) [{status}]"
        )

    if args.tree:
        print("\nWidget Tree:")
        for s in face.screens:
            _print_tree(s, 1)

    if args.resources:
        print("\nResources:")
        for i, r in enumerate(face.resources):
            cname = CF_NAMES.get(r.cf, f"cf{r.cf}")
            print(f"  [{i:02d}] cf={r.cf:2d} ({cname:10s}) {r.w:3d}x{r.h:3d}  stored={len(r.data):7d} B")

    if report.warnings:
        print("\nWarnings:")
        for w in report.warnings:
            print(f"  [WARN] {w}")
    if report.errors:
        print("\nErrors:")
        for e in report.errors:
            print(f"  [ERR]  {e}")
        return 1
    return 0


def _cmd_unpack(args: argparse.Namespace) -> int:
    face = unpack_to_dir(args.input_bin, args.out_dir, keep_raw=args.keep_raw)
    print(f"Unpacked {args.input_bin} -> {args.out_dir} ({face.name!r}, {len(face.resources)} resources)")
    if args.preview:
        prev_dir = Path(args.out_dir) / "previews"
        written = render_previews_to_dir(args.input_bin, prev_dir, circle_mask=args.circle)
        for label, p in written.items():
            print(f"Rendered {label} preview -> {p}")
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    binary = pack_from_dir(
        args.project_dir,
        args.output_bin,
        auto_preview=args.auto_preview,
        validate=not args.no_validate,
        device=args.device,
        allow_oversize=args.allow_oversize,
    )
    print(f"Packed {args.project_dir} -> {args.output_bin} ({len(binary):,} bytes)")
    if not args.no_validate:
        report = validate_bin(binary, device=args.device, allow_oversize=args.allow_oversize)
        for sb in report.screen_budgets:
            print(
                f"  RAM ({sb.screen_name}): {sb.decoded_bytes / 1e6:.2f} MB / "
                f"{WATCH_3_PRO_SCREEN_BUDGET / 1e6:.1f} MB"
            )
        for w in report.warnings:
            print(f"  [WARN] {w}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    raw = Path(args.input_bin).read_bytes()
    report = validate_bin(raw, device=args.device, allow_oversize=args.allow_oversize)
    print(f"File       : {args.input_bin} ({len(raw):,} bytes)")
    print(f"Device     : {args.device}")
    print(f"Resources  : {report.resource_count}")
    for sb in report.screen_budgets:
        print(
            f"Screen {sb.screen_name:4s}: {sb.decoded_bytes / 1e6:.2f} MB / "
            f"{WATCH_3_PRO_SCREEN_BUDGET / 1e6:.1f} MB ({'OK' if sb.within_budget else 'OVER'})"
        )
    for w in report.warnings:
        print(f"[WARN] {w}")
    if report.errors:
        for e in report.errors:
            print(f"[FAIL] {e}")
        return 1
    print("[PASS] All CRC32, strict LZ4 end-of-block, AOD thumbnail, dimension, and RAM checks passed.")
    return 0


def _cmd_preview(args: argparse.Namespace) -> int:
    h, m, s = _parse_time(args.time)
    sim = SimState(
        hour=h,
        minute=m,
        second=s,
        month=args.month,
        day=args.day,
        weekday=args.weekday,
        battery=args.battery,
        steps=args.steps,
        heart_rate=args.hr,
    )
    out_dir = Path(args.out) if args.out else (
        Path(args.source) / "previews" if Path(args.source).is_dir() else Path(args.source).with_suffix("")
    )
    written = render_previews_to_dir(args.source, out_dir, sim=sim, circle_mask=args.circle)
    for label, p in written.items():
        print(f"Rendered {label:6s} -> {p}")
    return 0


def _cmd_new(args: argparse.Namespace) -> int:
    template_dir = Path(args.template)
    if not (template_dir / "face.json").is_file():
        print(f"Template directory missing face.json: {template_dir}", file=sys.stderr)
        return 1
    out_dir = Path(args.out) if args.out else Path("watchfaces") / args.name
    if out_dir.exists():
        print(f"Target directory already exists: {out_dir}", file=sys.stderr)
        return 1

    shutil.copytree(template_dir, out_dir, ignore=shutil.ignore_patterns("*.bin", "previews"))

    face_json = out_dir / "face.json"
    doc = json.loads(face_json.read_text(encoding="utf-8"))
    face_name = args.display_name or args.name[:15]
    doc["name"] = face_name

    # Rebuild 16-byte header nameRaw while preserving original byte +0x17 tail
    tail_byte = 0x0A
    if doc.get("nameRaw") and len(doc["nameRaw"]) >= 32:
        tail_byte = bytes.fromhex(doc["nameRaw"])[15]
    nb = bytearray(16)
    enc = face_name.encode("utf-8")[:15]
    nb[: len(enc)] = enc
    nb[15] = tail_byte
    doc["nameRaw"] = bytes(nb).hex()

    # Update 0x86 display name node inside screens
    for screen in doc.get("screens", []):
        for sub in screen.get("subs", []):
            if sub.get("tag") == TAG_NAME and "text" in sub:
                sub["text"] = face_name

    face_json.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Created new watch face project {face_name!r} at {out_dir} (from {template_dir})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cmfwf",
        description="CMF Watch 3 Pro / Watch Pro 2 WFDL (.bin) watch face toolchain (FMC-compatible)",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="Inspect a .bin file or unpacked project directory")
    p_info.add_argument("target", help="Path to .bin file or unpacked project directory")
    p_info.add_argument("--tree", action="store_true", help="Print full TLV widget tree")
    p_info.add_argument("--resources", action="store_true", help="Print resource table")
    p_info.add_argument("--device", default="watch_3_pro", choices=["watch_3_pro", "watch_pro_2"])
    p_info.set_defaults(func=_cmd_info)

    p_unpack = sub.add_parser("unpack", help="Unpack a .bin watch face into face.json + PNG assets")
    p_unpack.add_argument("input_bin", help="Source .bin file")
    p_unpack.add_argument("out_dir", help="Destination project directory")
    p_unpack.add_argument("--keep-raw", action="store_true", help="Also save raw LZ4 resource payloads")
    p_unpack.add_argument("--preview", action="store_true", help="Also render normal/AOD previews")
    p_unpack.add_argument("--circle", action="store_true", help="Apply circular bezel mask to previews")
    p_unpack.set_defaults(func=_cmd_unpack)

    p_pack = sub.add_parser("pack", help="Pack face.json + PNG assets into a validated .bin file")
    p_pack.add_argument("project_dir", help="Unpacked watch face project directory")
    p_pack.add_argument("output_bin", help="Output .bin path")
    p_pack.add_argument(
        "--auto-preview",
        action="store_true",
        help="Automatically re-render 270x270 normal & AOD preview thumbnails before packing",
    )
    p_pack.add_argument("--no-validate", action="store_true", help="Skip Watch 3 Pro safety checks")
    p_pack.add_argument("--allow-oversize", action="store_true", help="Allow sides up to 580 px (warns >470 px)")
    p_pack.add_argument("--device", default="watch_3_pro", choices=["watch_3_pro", "watch_pro_2"])
    p_pack.set_defaults(func=_cmd_pack)

    p_verify = sub.add_parser("verify", help="Verify CRC32, strict LZ4 blocks, and Watch 3 Pro limits")
    p_verify.add_argument("input_bin", help="Path to .bin file")
    p_verify.add_argument("--device", default="watch_3_pro", choices=["watch_3_pro", "watch_pro_2"])
    p_verify.add_argument("--allow-oversize", action="store_true")
    p_verify.set_defaults(func=_cmd_verify)

    p_prev = sub.add_parser("preview", help="Render Normal and AOD 466x466 preview PNGs")
    p_prev.add_argument("source", help="Path to .bin file or unpacked project directory")
    p_prev.add_argument("-o", "--out", help="Output directory for normal.png and aod.png")
    p_prev.add_argument("--time", default="10:09:36", help="Simulated time HH:MM or HH:MM:SS (default 10:09:36)")
    p_prev.add_argument("--month", type=int, default=1, help="Simulated month 1..12 (default 1)")
    p_prev.add_argument("--day", type=int, default=8, help="Simulated day of month (default 8)")
    p_prev.add_argument("--weekday", type=int, default=4, help="Simulated weekday 0=Sun..6=Sat (default 4=Thu)")
    p_prev.add_argument("--battery", type=int, default=80, help="Simulated battery % (default 80)")
    p_prev.add_argument("--steps", type=int, default=6420, help="Simulated steps (default 6420)")
    p_prev.add_argument("--hr", type=int, default=72, help="Simulated heart rate (default 72)")
    p_prev.add_argument("--circle", action="store_true", help="Apply 466x466 circular bezel mask")
    p_prev.set_defaults(func=_cmd_preview)

    p_new = sub.add_parser("new", help="Create a new editable watch face project from the GD template")
    p_new.add_argument("name", help="Folder / watch face name (ASCII <= 15 chars recommended)")
    p_new.add_argument("--display-name", help="Optional display name inside face.json/header")
    p_new.add_argument("--template", default="watchfaces/GD", help="Source template dir (default watchfaces/GD)")
    p_new.add_argument("--out", help="Target directory (default watchfaces/<name>)")
    p_new.set_defaults(func=_cmd_new)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
