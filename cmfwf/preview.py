"""Watch face preview renderer (Normal 0x21 & AOD 0x22) and thumbnail generator."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .pixels import CF_RGB565, decode_resource_to_image, encode_image_to_resource
from .sources import (
    SimState,
    TAG_AOD,
    TAG_BIND,
    TAG_FMT,
    TAG_GROUP,
    TAG_HAND,
    TAG_IMAGE,
    TAG_MAIN,
    TAG_NAME,
    TAG_NUMBER,
    TAG_PIVOT,
    TAG_PREVIEW,
    TAG_PV_STRUCT,
    TAG_STRUCT,
)
from .wfdl import Face, Resource, load_face_from_dir, parse_bin

SCREEN_SIZE = 466
DEFAULT_THUMB_SIZE = 270


def _decode_all_images(face: Face) -> dict[int, Image.Image]:
    cache: dict[int, Image.Image] = {}
    for idx, r in enumerate(face.resources):
        try:
            cache[idx] = decode_resource_to_image(r.cf, r.w, r.h, r.data)
        except NotImplementedError:
            continue
    return cache


def _find_sub(node: dict[str, Any], tag: int) -> dict[str, Any] | None:
    for sub in node.get("subs", []):
        if sub.get("tag") == tag:
            return sub
    return None


def _is_visible(node: dict[str, Any], sim: SimState) -> bool:
    """Evaluate WFDL TAG_BIND (0x02) visibility conditions (matches FMC render.ts)."""
    bind = _find_sub(node, TAG_BIND)
    if not bind or not bind.get("hex"):
        return True
    raw = bytes.fromhex(bind["hex"])
    if not raw:
        return True
    count = raw[0]
    eq_conds: list[tuple[int, int]] = []
    other_conds: list[tuple[int, int, int]] = []
    for k in range(count):
        off = 1 + 5 * k
        if off + 5 > len(raw):
            break
        src_id = raw[off]
        op = raw[off + 1] & 0x7F
        val = raw[off + 2] | (raw[off + 3] << 8) | (raw[off + 4] << 16)
        if val & 0x800000:
            val -= 0x1000000
        if op in (1, 3):  # eq / noData
            eq_conds.append((src_id, val))
        else:
            other_conds.append((src_id, op, val))

    if eq_conds and not any(int(round(sim.value_for(sid))) == v for sid, v in eq_conds):
        return False
    for sid, op, v in other_conds:
        cur = sim.value_for(sid)
        if op == 2 and cur == v:
            return False
        if op == 4 and not (cur < v):
            return False
        if op == 5 and not (cur >= v):
            return False
        if op == 6 and not (cur <= v):
            return False
    return True


def _meta_info(struct_node: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """Return (w, h, source_id, sub_id, max_val) from a 14-byte struct meta."""
    meta = bytes.fromhex(struct_node["meta"])
    w = meta[0] | (meta[1] << 8)
    h = meta[2] | (meta[3] << 8)
    src_id = meta[9]
    sub_id = meta[10]
    max_val = meta[11] | (meta[12] << 8) | (meta[13] << 16)
    return w, h, src_id, sub_id, max_val


def _draw_rotated_hand(
    canvas: Image.Image,
    hand_img: Image.Image,
    x: int,
    y: int,
    pivot_x: int,
    pivot_y: int,
    angle_rad: float,
) -> None:
    cx = x + pivot_x
    cy = y + pivot_y
    ca = math.cos(angle_rad)
    sa = math.sin(angle_rad)
    # Inverse affine mapping (dst -> src) for clockwise rotation around (cx, cy)
    matrix = (
        ca,
        sa,
        pivot_x - cx * ca - cy * sa,
        -sa,
        ca,
        pivot_y + cx * sa - cy * ca,
    )
    rotated = hand_img.transform(
        canvas.size,
        Image.Transform.AFFINE,
        matrix,
        resample=Image.Resampling.BICUBIC,
    )
    canvas.alpha_composite(rotated)


def _draw_node(
    canvas: Image.Image,
    node: dict[str, Any],
    images: dict[int, Image.Image],
    sim: SimState,
    offset: tuple[int, int] = (0, 0),
) -> None:
    tag = node.get("tag")
    if tag in (TAG_PREVIEW, TAG_NAME):
        return
    if not _is_visible(node, sim):
        return

    if tag == TAG_GROUP:
        st = _find_sub(node, TAG_STRUCT)
        gx = offset[0] + (int(st["x"]) if st and "x" in st else 0)
        gy = offset[1] + (int(st["y"]) if st and "y" in st else 0)
        for sub in node.get("subs", []):
            if sub.get("tag") != TAG_STRUCT:
                _draw_node(canvas, sub, images, sim, (gx, gy))
        return

    st = _find_sub(node, TAG_STRUCT)
    if st is None or "images" not in st:
        return

    frame_ids: list[int] = st["images"]
    if not frame_ids:
        return

    x = offset[0] + int(st.get("x", 0))
    y = offset[1] + int(st.get("y", 0))
    _, _, src_id, _, max_val = _meta_info(st)

    if tag == TAG_IMAGE:
        if len(frame_ids) == 1:
            idx = frame_ids[0]
        else:
            val = math.floor(sim.value_for(src_id))
            idx = frame_ids[val % len(frame_ids)]
        img = images.get(idx)
        if img is not None:
            canvas.alpha_composite(img, dest=(x, y))
        return

    if tag == TAG_NUMBER:
        fmt_node = _find_sub(node, TAG_FMT)
        pad_zero = False
        digits = 0
        if fmt_node and fmt_node.get("hex"):
            fmt_byte = int(fmt_node["hex"][:2], 16)
            pad_zero = bool(fmt_byte & 0x80)
            digits = fmt_byte & 0x7F

        val = int(round(sim.value_for(src_id)))
        if src_id == 0x18 and len(frame_ids) == 7:
            # Weekday sprite list (0=Sun..6=Sat)
            img = images.get(frame_ids[val % 7])
            if img is not None:
                canvas.alpha_composite(img, dest=(x, y))
            return

        s = str(abs(val))
        if pad_zero and digits > 0:
            s = s.zfill(digits)

        cx = x
        for ch in s:
            d = int(ch)
            idx = frame_ids[d] if d < len(frame_ids) else frame_ids[0]
            img = images.get(idx)
            if img is not None:
                canvas.alpha_composite(img, dest=(cx, y))
                cx += img.width
        return

    if tag == TAG_HAND:
        piv = _find_sub(node, TAG_PIVOT)
        pivot_x = int(piv.get("pivotX", 0)) if piv else 0
        pivot_y = int(piv.get("pivotY", 0)) if piv else 0
        img = images.get(frame_ids[0])
        if img is None:
            return
        v = sim.value_for(src_id)
        denom = float(max_val) if max_val > 0 else 60.0
        angle = (v / denom) * 2.0 * math.pi
        _draw_rotated_hand(canvas, img, x, y, pivot_x, pivot_y, angle)


def apply_circle_mask(img: Image.Image) -> Image.Image:
    """Mask a square watch face render into a round AMOLED bezel silhouette."""
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, w - 1, h - 1), fill=255)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def render_screen(
    face: Face,
    screen_tag: int = TAG_MAIN,
    *,
    sim: SimState | None = None,
    circle_mask: bool = False,
    images_cache: dict[int, Image.Image] | None = None,
) -> Image.Image | None:
    """Render a screen (`TAG_MAIN` or `TAG_AOD`) at 466x466."""
    screen = next((s for s in face.screens if s.get("tag") == screen_tag), None)
    if screen is None:
        return None
    state = sim or SimState()
    imgs = images_cache if images_cache is not None else _decode_all_images(face)
    canvas = Image.new("RGBA", (SCREEN_SIZE, SCREEN_SIZE), (0, 0, 0, 255))
    for sub in screen.get("subs", []):
        _draw_node(canvas, sub, imgs, state)
    if circle_mask:
        return apply_circle_mask(canvas)
    return canvas


def update_face_previews(
    face: Face,
    *,
    sim: SimState | None = None,
    prefer_c_lz4: bool = True,
) -> list[int]:
    """Re-render existing `0x28` preview thumbnails (typically 270x270 RGB565) in place.

    Returns the list of updated resource indices.
    """
    state = sim or SimState()
    imgs = _decode_all_images(face)
    updated: list[int] = []
    for screen in face.screens:
        stag = screen.get("tag")
        if stag not in (TAG_MAIN, TAG_AOD):
            continue
        pv = _find_sub(screen, TAG_PREVIEW)
        if not pv:
            continue
        pv_struct = _find_sub(pv, TAG_PV_STRUCT)
        if not pv_struct or not pv_struct.get("images"):
            continue
        res_idx = pv_struct["images"][0]
        old_res = face.resources[res_idx]
        target_size = (old_res.w or DEFAULT_THUMB_SIZE, old_res.h or DEFAULT_THUMB_SIZE)
        rendered = render_screen(face, stag, sim=state, circle_mask=False, images_cache=imgs)
        if rendered is None:
            continue
        thumb = rendered.resize(target_size, Image.Resampling.LANCZOS)
        cf = old_res.cf if old_res.cf in (CF_RGB565, 5) else CF_RGB565
        w, h, payload = encode_image_to_resource(thumb, cf, prefer_c_lz4=prefer_c_lz4)
        face.resources[res_idx] = Resource(cf=cf, w=w, h=h, data=payload, extra=old_res.extra)
        updated.append(res_idx)
    return updated


def render_previews_to_dir(
    source: str | Path,
    out_dir: str | Path,
    *,
    sim: SimState | None = None,
    circle_mask: bool = False,
) -> dict[str, Path]:
    """Render `normal.png` and (if present) `aod.png` from a `.bin` file or project dir."""
    src = Path(source)
    face = parse_bin(src.read_bytes()) if src.is_file() else load_face_from_dir(src)
    imgs = _decode_all_images(face)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    for label, stag in (("normal", TAG_MAIN), ("aod", TAG_AOD)):
        rendered = render_screen(face, stag, sim=sim, circle_mask=circle_mask, images_cache=imgs)
        if rendered is not None:
            p = out / f"{label}.png"
            rendered.save(p, format="PNG")
            written[label] = p
    return written
