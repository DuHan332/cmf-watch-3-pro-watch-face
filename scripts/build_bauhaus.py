#!/usr/bin/env python3
"""Generate the Bauhaus minimal analog + 24h digital watch face for CMF Watch 3 Pro.

Style:
  - True AMOLED matte black dial (#000000) with subtle architectural grid
  - Dotted minute track + Bauhaus hour batons + Kandinsky primary cardinal markers:
      12 o'clock: Red square (#E03C31)
       3 o'clock: Yellow triangle (#F2C12E) pointing into the 3h Weekday/Date window
       9 o'clock: Blue circle (#2563B8)
  - Iconic NOMOS / Bauhaus even-hour numerals (2 · 4 · 8 · 10) in a bespoke
    geometric Bauhaus / Max Bill vector typeface
  - Upper-dial 24-hour digital clock (HH:MM) above a tri-color Bauhaus micro-bar
  - Tri-color Bauhaus hands: Blue hour baton, Yellow minute baton, Red sweep second
  - 3 o'clock architectural Weekday + Day aperture
  - Ultra-low-power tri-color outlined AMOLED AOD mode with mandatory 270x270 thumbnail
"""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for p in (str(REPO_ROOT), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from bauhaus_font import draw_bauhaus_digit, draw_bauhaus_number
from cmfwf.pixels import CF_RGB565, CF_RGB565_A8
from cmfwf.preview import render_previews_to_dir
from cmfwf.sources import (
    SimState,
    TAG_AOD,
    TAG_FMT,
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
from cmfwf.validate import validate_bin
from cmfwf.wfdl import pack_from_dir

# Canvas & supersampling
SIZE = 466
CX = SIZE // 2  # 233
CY = SIZE // 2  # 233
SS = 4  # 4x supersampling for razor-sharp vector anti-aliasing

# Bauhaus palette (AMOLED dark edition)
BLACK = (0, 0, 0, 255)
DIAL_INNER = (9, 9, 11, 255)
GRID_LINE = (32, 32, 38, 255)
GRID_FAINT = (22, 22, 27, 255)
FRAME_FILL = (14, 14, 17, 255)
FRAME_STROKE = (58, 58, 68, 255)
DOT_MINOR = (118, 118, 128, 255)
CHALK = (244, 241, 234, 255)
CHALK_MUTED = (200, 196, 188, 255)
COLON_COLOR = (165, 162, 155, 255)

BAUHAUS_RED = (224, 60, 49, 255)
BAUHAUS_YELLOW = (242, 193, 46, 255)
BAUHAUS_BLUE = (46, 116, 214, 255)  # Vivid Bauhaus cobalt for crisp AMOLED contrast

# AOD dimmed palette (low OPR for AMOLED, preserving tri-color Bauhaus DNA)
AOD_TICK = (92, 92, 102, 255)
AOD_HAND_FILL = (14, 14, 18, 255)
AOD_RED = (148, 44, 36, 255)
AOD_YELLOW = (164, 134, 38, 255)
AOD_BLUE = (52, 106, 186, 255)

FONT_REGULAR = "/usr/share/fonts/truetype/freefont/FreeSans.ttf"


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _s(v: float) -> float:
    return v * SS


def _draw_thick_radial_tick(
    draw: ImageDraw.ImageDraw,
    angle_deg: float,
    r_inner: float,
    r_outer: float,
    width: float,
    color: tuple[int, int, int, int],
) -> None:
    """Draw a crisp rectangular tick at angle_deg (0 = 12 o'clock, clockwise)."""
    rad = math.radians(angle_deg - 90.0)
    ca, sa = math.cos(rad), math.sin(rad)
    px, py = -sa, ca
    hw = _s(width) / 2.0
    x1, y1 = _s(CX + r_inner * ca), _s(CY + r_inner * sa)
    x2, y2 = _s(CX + r_outer * ca), _s(CY + r_outer * sa)
    poly = [
        (x1 - px * hw, y1 - py * hw),
        (x1 + px * hw, y1 + py * hw),
        (x2 + px * hw, y2 + py * hw),
        (x2 - px * hw, y2 - py * hw),
    ]
    draw.polygon(poly, fill=color)


def _draw_radial_dot(
    draw: ImageDraw.ImageDraw,
    angle_deg: float,
    radius: float,
    dot_r: float,
    color: tuple[int, int, int, int],
) -> None:
    """Draw a crisp circular dot at (radius, angle_deg)."""
    rad = math.radians(angle_deg - 90.0)
    x = _s(CX + radius * math.cos(rad))
    y = _s(CY + radius * math.sin(rad))
    r = _s(dot_r)
    draw.ellipse((x - r, y - r, x + r, y + r), fill=color)


def _draw_tracked_text(
    draw: ImageDraw.ImageDraw,
    center_x: float,
    center_y: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    tracking: float = 0.0,
) -> None:
    """Draw horizontally tracked text accurately centered at (center_x, center_y)."""
    widths = [draw.textlength(ch, font=font) for ch in text]
    total_w = sum(widths) + tracking * max(0, len(text) - 1)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_h = bbox[3] - bbox[1]
    x = center_x - total_w / 2.0
    y = center_y - text_h / 2.0 - bbox[1]
    for ch, w in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=fill)
        x += w + tracking


def render_main_bg() -> Image.Image:
    """Render 466x466 Bauhaus main dial background with 4x supersampling."""
    W = SIZE * SS
    img = Image.new("RGBA", (W, W), BLACK)
    draw = ImageDraw.Draw(img)

    # Subtle recessed inner dial plane & architectural guide circles
    r_inner_plane = _s(213)
    draw.ellipse(
        (_s(CX) - r_inner_plane, _s(CY) - r_inner_plane, _s(CX) + r_inner_plane, _s(CY) + r_inner_plane),
        fill=DIAL_INNER,
        outline=GRID_LINE,
        width=max(1, int(_s(1.0))),
    )

    # Inner Bauhaus geometric construction ring
    r_guide = _s(146)
    draw.ellipse(
        (_s(CX) - r_guide, _s(CY) - r_guide, _s(CX) + r_guide, _s(CY) + r_guide),
        outline=GRID_FAINT,
        width=max(1, int(_s(1.0))),
    )

    # Delicate center architectural ring around hub
    r_hub_ring = _s(24)
    draw.ellipse(
        (_s(CX) - r_hub_ring, _s(CY) - r_hub_ring, _s(CX) + r_hub_ring, _s(CY) + r_hub_ring),
        outline=GRID_LINE,
        width=max(1, int(_s(1.0))),
    )

    # 60-minute perimeter track: circular dots for minutes, crisp batons for hours
    numbered_hours = {10, 20, 40, 50}  # 2, 4, 8, 10 o'clock
    for i in range(60):
        deg = i * 6.0
        if i in (0, 15, 30, 45):
            if i == 30:
                # 6 o'clock elongated Bauhaus baton (matches 1, 5, 7, 11)
                _draw_thick_radial_tick(draw, deg, 196, 224, 3.4, CHALK)
            continue
        if i in numbered_hours:
            _draw_thick_radial_tick(draw, deg, 209, 224, 2.8, CHALK)
        elif i % 5 == 0:
            _draw_thick_radial_tick(draw, deg, 196, 224, 3.2, CHALK)
        else:
            # Minimalist circular minute dots
            _draw_radial_dot(draw, deg, 218.5, 1.85, DOT_MINOR)

    # --- Kandinsky Bauhaus Cardinal Geometric Markers (r = 213) ---
    # 12 o'clock: Bauhaus Red Square
    sq_half = _s(7.4)
    sq_cy = _s(CY - 213)
    draw.rectangle(
        (_s(CX) - sq_half, sq_cy - sq_half, _s(CX) + sq_half, sq_cy + sq_half),
        fill=BAUHAUS_RED,
    )

    # 3 o'clock: Bauhaus Yellow Equilateral Triangle (pointing into the 3h date window)
    tri_cx = _s(CX + 213)
    tri_cy = _s(CY)
    tri_r = _s(9.0)
    tri_pts = [
        (tri_cx - tri_r, tri_cy),
        (tri_cx + tri_r * 0.65, tri_cy - tri_r * 0.92),
        (tri_cx + tri_r * 0.65, tri_cy + tri_r * 0.92),
    ]
    draw.polygon(tri_pts, fill=BAUHAUS_YELLOW)

    # 9 o'clock: Bauhaus Blue Circle
    cir_cx = _s(CX - 213)
    cir_cy = _s(CY)
    cir_r = _s(7.8)
    draw.ellipse(
        (cir_cx - cir_r, cir_cy - cir_r, cir_cx + cir_r, cir_cy + cir_r),
        fill=BAUHAUS_BLUE,
    )

    # --- Iconic Bauhaus Geometric Even-Hour Numerals (2, 4, 8, 10) ---
    num_r = 171.0
    for hour_val, label in ((2, "2"), (4, "4"), (8, "8"), (10, "10")):
        rad = math.radians(hour_val * 30.0 - 90.0)
        nx = _s(CX + num_r * math.cos(rad))
        ny = _s(CY + num_r * math.sin(rad))
        draw_bauhaus_number(
            draw,
            label,
            nx,
            ny,
            cap_h=_s(34.5),
            fill=CHALK,
            stroke_ratio=0.105,
            spacing_ratio=0.10,
        )

    # --- Upper-Dial 24h Digital Clock Colon + Primary Color Micro-Bar ---
    colon_r = _s(1.65)
    for cy_dot in (113.5, 122.5):
        draw.ellipse(
            (_s(CX) - colon_r, _s(cy_dot) - colon_r, _s(CX) + colon_r, _s(cy_dot) + colon_r),
            fill=COLON_COLOR,
        )

    bar_y0, bar_y1 = _s(137.5), _s(140.1)
    seg_w = _s(20.0)
    bar_x0 = _s(CX) - seg_w * 1.5
    draw.rectangle((bar_x0, bar_y0, bar_x0 + seg_w, bar_y1), fill=BAUHAUS_RED)
    draw.rectangle((bar_x0 + seg_w, bar_y0, bar_x0 + seg_w * 2, bar_y1), fill=BAUHAUS_YELLOW)
    draw.rectangle((bar_x0 + seg_w * 2, bar_y0, bar_x0 + seg_w * 3, bar_y1), fill=BAUHAUS_BLUE)

    # --- 3 O'clock Architectural Weekday + Day Aperture (centered vertically at y=233) ---
    # Frame: x=308..418 (w=110), y=217..249 (h=32), divider at x=372
    draw.rounded_rectangle(
        (_s(308), _s(217), _s(418), _s(249)),
        radius=_s(3.5),
        fill=FRAME_FILL,
        outline=FRAME_STROKE,
        width=max(1, int(_s(1.3))),
    )
    draw.line(
        (_s(372), _s(223), _s(372), _s(243)),
        fill=FRAME_STROKE,
        width=max(1, int(_s(1.2))),
    )

    return img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def render_aod_bg() -> Image.Image:
    """Render ultra-low-power 466x466 AMOLED Bauhaus AOD background."""
    W = SIZE * SS
    img = Image.new("RGBA", (W, W), BLACK)
    draw = ImageDraw.Draw(img)

    for h in range(12):
        deg = h * 30.0
        if h in (0, 3, 9):
            continue
        _draw_thick_radial_tick(draw, deg, 206, 222, 2.6, AOD_TICK)

    sq_half = _s(5.8)
    sq_cy = _s(CY - 213)
    draw.rectangle(
        (_s(CX) - sq_half, sq_cy - sq_half, _s(CX) + sq_half, sq_cy + sq_half),
        fill=AOD_RED,
    )

    tri_cx, tri_cy, tri_r = _s(CX + 213), _s(CY), _s(7.2)
    draw.polygon(
        [
            (tri_cx - tri_r, tri_cy),
            (tri_cx + tri_r * 0.65, tri_cy - tri_r * 0.92),
            (tri_cx + tri_r * 0.65, tri_cy + tri_r * 0.92),
        ],
        fill=AOD_YELLOW,
    )

    cir_cx, cir_cy, cir_r = _s(CX - 213), _s(CY), _s(6.2)
    draw.ellipse(
        (cir_cx - cir_r, cir_cy - cir_r, cir_cx + cir_r, cir_cy + cir_r),
        fill=AOD_BLUE,
    )

    return img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def render_hour_hand(*, aod: bool = False) -> tuple[Image.Image, int, int]:
    """Render Bauhaus Blue baton hour hand. Returns (img, pivot_x, pivot_y)."""
    w, h = 24, 158
    px, py = 12, 125
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx = _s(px)
    hw = _s(5.2)
    y_tip = _s(3.0)
    y_tail = _s(h - 4.0)

    if aod:
        # Solid dimmed Bauhaus Blue baton for clean AOD legibility
        draw.rounded_rectangle(
            (cx - hw, y_tip, cx + hw, y_tail),
            radius=_s(1.4),
            fill=AOD_BLUE,
        )
        gw = _s(1.3)
        draw.rectangle((cx - gw, _s(46), cx + gw, _s(py - 12)), fill=(12, 20, 34, 255))
        hr = _s(8.0)
        draw.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=AOD_BLUE)
    else:
        draw.rounded_rectangle(
            (cx - hw - _s(1.2), y_tip - _s(1.0), cx + hw + _s(1.2), y_tail + _s(1.0)),
            radius=_s(2.0),
            fill=(0, 0, 0, 185),
        )
        draw.rounded_rectangle(
            (cx - hw, y_tip, cx + hw, y_tail),
            radius=_s(1.4),
            fill=BAUHAUS_BLUE,
        )
        # Subtle dark architectural slot on inner shaft
        gw = _s(1.3)
        draw.rectangle((cx - gw, _s(46), cx + gw, _s(py - 12)), fill=(16, 26, 44, 255))
        hr = _s(8.0)
        draw.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=BAUHAUS_BLUE)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_minute_hand(*, aod: bool = False) -> tuple[Image.Image, int, int]:
    """Render Bauhaus Yellow baton minute hand. Returns (img, pivot_x, pivot_y)."""
    w, h = 20, 218
    px, py = 10, 181
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx = _s(px)
    hw = _s(3.6)
    y_tip = _s(2.0)
    y_tail = _s(h - 3.0)

    if aod:
        # Solid dimmed Bauhaus Yellow baton + solid muted Red hub cap
        draw.rounded_rectangle(
            (cx - hw - _s(1.0), y_tip - _s(0.8), cx + hw + _s(1.0), y_tail + _s(0.8)),
            radius=_s(1.6),
            fill=(0, 0, 0, 180),
        )
        draw.rounded_rectangle(
            (cx - hw, y_tip, cx + hw, y_tail),
            radius=_s(1.2),
            fill=AOD_YELLOW,
        )
        hr = _s(6.8)
        draw.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=AOD_RED)
        pin = _s(2.2)
        draw.ellipse((cx - pin, _s(py) - pin, cx + pin, _s(py) + pin), fill=BLACK)
    else:
        draw.rounded_rectangle(
            (cx - hw - _s(1.2), y_tip - _s(1.0), cx + hw + _s(1.2), y_tail + _s(1.0)),
            radius=_s(1.8),
            fill=(0, 0, 0, 185),
        )
        draw.rounded_rectangle(
            (cx - hw, y_tip, cx + hw, y_tail),
            radius=_s(1.2),
            fill=BAUHAUS_YELLOW,
        )
        hr = _s(7.0)
        draw.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=BAUHAUS_YELLOW)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_second_hand() -> tuple[Image.Image, int, int]:
    """Render Bauhaus Vermilion Red sweep second hand with counterweight ring & hub cap."""
    w, h = 20, 252
    px, py = 10, 203
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    cx = _s(px)
    needle_poly = [
        (cx - _s(0.95), _s(3.0)),
        (cx + _s(0.95), _s(3.0)),
        (cx + _s(1.55), _s(py + 34.0)),
        (cx - _s(1.55), _s(py + 34.0)),
    ]
    draw.polygon(needle_poly, fill=BAUHAUS_RED)

    cw_cy = _s(py + 38.0)
    cw_r = _s(4.6)
    draw.ellipse((cx - cw_r, cw_cy - cw_r, cx + cw_r, cw_cy + cw_r), fill=BAUHAUS_RED)
    cw_in = _s(2.1)
    draw.ellipse((cx - cw_in, cw_cy - cw_in, cx + cw_in, cw_cy + cw_in), fill=DIAL_INNER)

    hr = _s(6.8)
    draw.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=BAUHAUS_RED)
    pin = _s(2.2)
    draw.ellipse((cx - pin, _s(py) - pin, cx + pin, _s(py) + pin), fill=BLACK)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_clock_digit_sprites() -> list[Image.Image]:
    """Render 10 Bauhaus geometric digits (0..9) sized 16x24 for upper 24h digital clock."""
    w, h = 16, 24
    out: list[Image.Image] = []
    for d in range(10):
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        draw_bauhaus_digit(
            draw,
            str(d),
            _s(w / 2.0),
            _s(h / 2.0),
            cap_h=_s(20.5),
            fill=CHALK,
            stroke_ratio=0.118,
        )
        out.append(im.resize((w, h), Image.Resampling.LANCZOS))
    return out


def render_weekday_sprites() -> list[Image.Image]:
    """Render 7 weekday sprites (0=SUN..6=SAT) sized 56x20 for the 3 o'clock aperture."""
    w, h = 56, 20
    labels = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
    font = _load_font(FONT_REGULAR, int(_s(14.5)))
    out: list[Image.Image] = []
    for lbl in labels:
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        color = BAUHAUS_RED if lbl == "SUN" else CHALK_MUTED
        _draw_tracked_text(draw, _s(w / 2.0), _s(h / 2.0), lbl, font, color, tracking=_s(1.4))
        out.append(im.resize((w, h), Image.Resampling.LANCZOS))
    return out


def render_day_digit_sprites() -> list[Image.Image]:
    """Render 10 Bauhaus geometric day digits (0..9) sized 13x20 for the 3 o'clock aperture."""
    w, h = 13, 20
    out: list[Image.Image] = []
    for d in range(10):
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        draw_bauhaus_digit(
            draw,
            str(d),
            _s(w / 2.0),
            _s(h / 2.0),
            cap_h=_s(15.2),
            fill=CHALK,
            stroke_ratio=0.132,
        )
        out.append(im.resize((w, h), Image.Resampling.LANCZOS))
    return out


def build_bauhaus_project() -> Path:
    out_dir = REPO_ROOT / "watchfaces" / "Bauhaus"
    assets_dir = out_dir / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    main_bg = render_main_bg()
    aod_bg = render_aod_bg()
    clock_digits = render_clock_digit_sprites()
    weekdays = render_weekday_sprites()
    day_digits = render_day_digit_sprites()
    hour_hand, h_px, h_py = render_hour_hand(aod=False)
    min_hand, m_px, m_py = render_minute_hand(aod=False)
    sec_hand, s_px, s_py = render_second_hand()
    aod_hour, ah_px, ah_py = render_hour_hand(aod=True)
    aod_min, am_px, am_py = render_minute_hand(aod=True)

    placeholder_thumb = Image.new("RGB", (270, 270), (0, 0, 0))

    resources_spec: list[tuple[str, int, Image.Image]] = [
        ("000_main_preview.png", CF_RGB565, placeholder_thumb),
        ("001_main_bg.png", CF_RGB565_A8, main_bg),
    ]

    hour24_start = len(resources_spec)
    for i, im in enumerate(clock_digits):
        resources_spec.append((f"{len(resources_spec):03d}_main_hour_24h_{i}.png", CF_RGB565_A8, im))

    minute_start = len(resources_spec)
    for i, im in enumerate(clock_digits):
        resources_spec.append((f"{len(resources_spec):03d}_main_minute_{i}.png", CF_RGB565_A8, im))

    weekday_start = len(resources_spec)
    for i, im in enumerate(weekdays):
        resources_spec.append((f"{len(resources_spec):03d}_main_weekday_{i}.png", CF_RGB565_A8, im))

    day_start = len(resources_spec)
    for i, im in enumerate(day_digits):
        resources_spec.append((f"{len(resources_spec):03d}_main_day_{i}.png", CF_RGB565_A8, im))

    hour_idx = len(resources_spec)
    resources_spec.append((f"{hour_idx:03d}_main_hand_hour.png", CF_RGB565_A8, hour_hand))
    min_idx = len(resources_spec)
    resources_spec.append((f"{min_idx:03d}_main_hand_minute.png", CF_RGB565_A8, min_hand))
    sec_idx = len(resources_spec)
    resources_spec.append((f"{sec_idx:03d}_main_hand_second.png", CF_RGB565_A8, sec_hand))

    aod_prev_idx = len(resources_spec)
    resources_spec.append((f"{aod_prev_idx:03d}_aod_preview.png", CF_RGB565, placeholder_thumb))
    aod_bg_idx = len(resources_spec)
    resources_spec.append((f"{aod_bg_idx:03d}_aod_bg.png", CF_RGB565_A8, aod_bg))
    aod_hour_idx = len(resources_spec)
    resources_spec.append((f"{aod_hour_idx:03d}_aod_hand_hour.png", CF_RGB565_A8, aod_hour))
    aod_min_idx = len(resources_spec)
    resources_spec.append((f"{aod_min_idx:03d}_aod_hand_minute.png", CF_RGB565_A8, aod_min))

    res_manifest = []
    for idx, (fname, cf, im) in enumerate(resources_spec):
        im.save(assets_dir / fname, format="PNG")
        res_manifest.append(
            {
                "index": idx,
                "cf": cf,
                "cfName": "RGB565" if cf == CF_RGB565 else "RGB565+A8",
                "w": im.width,
                "h": im.height,
                "file": f"assets/{fname}",
            }
        )

    nb = bytearray(16)
    enc = b"Bauhaus"
    nb[: len(enc)] = enc
    nb[15] = 0x0A

    def make_meta(src_id: int, max_val: int) -> str:
        m = bytearray(14)
        m[9] = src_id & 0xFF
        m[11] = max_val & 0xFF
        m[12] = (max_val >> 8) & 0xFF
        m[13] = (max_val >> 16) & 0xFF
        return bytes(m).hex()

    screens = [
        {
            "tag": TAG_MAIN,
            "subs": [
                {"tag": TAG_NAME, "text": "Bauhaus"},
                {
                    "tag": TAG_PREVIEW,
                    "subs": [
                        {
                            "tag": TAG_PV_STRUCT,
                            "prefix": "0000000000",
                            "refType": 0x61,
                            "images": [0],
                        }
                    ],
                },
                {
                    "tag": TAG_IMAGE,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 0,
                            "y": 0,
                            "meta": make_meta(0x00, 0),
                            "refType": 0x61,
                            "images": [1],
                        }
                    ],
                },
                # Upper 24h digital hour (x=195..227, y=106)
                {
                    "tag": TAG_NUMBER,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 195,
                            "y": 106,
                            "meta": make_meta(0x07, 100000),
                            "refType": 0x61,
                            "images": list(range(hour24_start, hour24_start + 10)),
                        },
                        {"tag": TAG_FMT, "hex": "82"},
                    ],
                },
                # Upper 24h digital minute (x=239..271, y=106)
                {
                    "tag": TAG_NUMBER,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 239,
                            "y": 106,
                            "meta": make_meta(0x0B, 100000),
                            "refType": 0x61,
                            "images": list(range(minute_start, minute_start + 10)),
                        },
                        {"tag": TAG_FMT, "hex": "82"},
                    ],
                },
                # 3 o'clock Weekday (left compartment of 3h frame: x=312..368, y=223..243)
                {
                    "tag": TAG_NUMBER,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 312,
                            "y": 223,
                            "meta": make_meta(0x18, 100000),
                            "refType": 0x61,
                            "images": list(range(weekday_start, weekday_start + 7)),
                        },
                        {"tag": TAG_FMT, "hex": "81"},
                    ],
                },
                # 3 o'clock Day of month (right compartment of 3h frame: x=382..408, y=223..243)
                {
                    "tag": TAG_NUMBER,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 382,
                            "y": 223,
                            "meta": make_meta(0x17, 100000),
                            "refType": 0x61,
                            "images": list(range(day_start, day_start + 10)),
                        },
                        {"tag": TAG_FMT, "hex": "82"},
                    ],
                },
                # Hour hand (Bauhaus Blue, pivot centered at 233, 233)
                {
                    "tag": TAG_HAND,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": CX - h_px,
                            "y": CY - h_py,
                            "meta": make_meta(0x0A, 60),
                            "refType": 0x61,
                            "images": [hour_idx],
                        },
                        {"tag": TAG_PIVOT, "flag": 1, "pivotX": h_px, "pivotY": h_py},
                    ],
                },
                # Minute hand (Bauhaus Yellow, pivot centered at 233, 233)
                {
                    "tag": TAG_HAND,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": CX - m_px,
                            "y": CY - m_py,
                            "meta": make_meta(0x0E, 60),
                            "refType": 0x61,
                            "images": [min_idx],
                        },
                        {"tag": TAG_PIVOT, "flag": 1, "pivotX": m_px, "pivotY": m_py},
                    ],
                },
                # Second hand (Bauhaus Red, pivot centered at 233, 233)
                {
                    "tag": TAG_HAND,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": CX - s_px,
                            "y": CY - s_py,
                            "meta": make_meta(0x12, 60),
                            "refType": 0x61,
                            "images": [sec_idx],
                        },
                        {"tag": TAG_PIVOT, "flag": 1, "pivotX": s_px, "pivotY": s_py},
                    ],
                },
            ],
        },
        {
            "tag": TAG_AOD,
            "subs": [
                {
                    "tag": TAG_PREVIEW,
                    "subs": [
                        {
                            "tag": TAG_PV_STRUCT,
                            "prefix": "0000000000",
                            "refType": 0x61,
                            "images": [aod_prev_idx],
                        }
                    ],
                },
                {
                    "tag": TAG_IMAGE,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 0,
                            "y": 0,
                            "meta": make_meta(0x00, 0),
                            "refType": 0x61,
                            "images": [aod_bg_idx],
                        }
                    ],
                },
                {
                    "tag": TAG_HAND,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": CX - ah_px,
                            "y": CY - ah_py,
                            "meta": make_meta(0x0A, 60),
                            "refType": 0x61,
                            "images": [aod_hour_idx],
                        },
                        {"tag": TAG_PIVOT, "flag": 1, "pivotX": ah_px, "pivotY": ah_py},
                    ],
                },
                {
                    "tag": TAG_HAND,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": CX - am_px,
                            "y": CY - am_py,
                            "meta": make_meta(0x0E, 60),
                            "refType": 0x61,
                            "images": [aod_min_idx],
                        },
                        {"tag": TAG_PIVOT, "flag": 1, "pivotX": am_px, "pivotY": am_py},
                    ],
                },
            ],
        },
    ]

    face_doc = {
        "schema": "cmfwf/v1 (FMC-compatible)",
        "name": "Bauhaus",
        "nameRaw": bytes(nb).hex(),
        "version": 1,
        "screens": screens,
        "resources": res_manifest,
    }
    (out_dir / "face.json").write_text(
        json.dumps(face_doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    sim = SimState(hour=10, minute=8, second=35, day=8, weekday=4)
    previews_dir = out_dir / "previews"
    render_previews_to_dir(out_dir, previews_dir, sim=sim, circle_mask=True)

    raw_prev_dir = out_dir / "_tmp_thumbs"
    written_raw = render_previews_to_dir(out_dir, raw_prev_dir, sim=sim, circle_mask=False)
    Image.open(written_raw["normal"]).resize((270, 270), Image.Resampling.LANCZOS).save(
        assets_dir / "000_main_preview.png", format="PNG"
    )
    Image.open(written_raw["aod"]).resize((270, 270), Image.Resampling.LANCZOS).save(
        assets_dir / f"{aod_prev_idx:03d}_aod_preview.png", format="PNG"
    )
    for p in written_raw.values():
        p.unlink()
    raw_prev_dir.rmdir()

    out_bin = out_dir / "Bauhaus.bin"
    binary = pack_from_dir(out_dir, out_bin, auto_preview=False, validate=True, device="watch_3_pro")
    report = validate_bin(binary, device="watch_3_pro")
    assert report.ok, f"Validation failed: {report.errors}"

    print(f"Built {out_dir}")
    print(f"Packed {out_bin} ({len(binary):,} bytes, {report.resource_count} resources)")
    for sb in report.screen_budgets:
        print(f"  RAM ({sb.screen_name}): {sb.decoded_bytes / 1e6:.2f} MB / 5.0 MB")
    return out_bin


if __name__ == "__main__":
    build_bauhaus_project()
