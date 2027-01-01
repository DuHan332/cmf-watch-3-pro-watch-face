#!/usr/bin/env python3
"""Generate the Black Speedmaster-inspired Moonphase watch face for CMF Watch 3 Pro.

Features:
  - Deep obsidian-black ceramic tachymeter bezel (authentic Speedmaster scale)
  - Radial sunburst obsidian-black dial with 1/5s precision minute track and
    faceted rhodium-silver applied baton indices
  - 6 o'clock photorealistic cratered metallic-silver Moonphase subdial:
      * 28 procedurally rendered 3D-lit lunar phase sprites
      * True 2027 astronomical moonphase accuracy across all 365 days using
        12 monthly `0x02` visibility-bound `0x30` pickers sharing the 28 sprites
        via `refType=0x01` (live on both Main and AOD screens)
  - 9 o'clock authentic Speedmaster Moonphase coaxial twin-hand subdial:
      * Outer 1..31 Pointer Date scale + red-crescent-tipped date hand (0x17, max=31)
      * Inner 60/20/40 Small Seconds scale + silver small seconds hand (0x12, max=60)
  - 3 o'clock Analog Power/Battery Gauge subdial:
      * 0..100 precision scale with subtle red low-battery arc (0..20%)
      * Live analog battery hand (0x24, max=100)
  - Rhodium-silver Speedmaster baton hands + red-tipped sweep second hand
  - Pure-black AMOLED AOD with calm solid matte silver hands + live 6h moonphase
"""

from __future__ import annotations

import calendar
import datetime as dt
import json
import math
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cmfwf.pixels import CF_RGB565, CF_RGB565_A8
from cmfwf.preview import render_previews_to_dir
from cmfwf.sources import (
    SimState,
    TAG_AOD,
    TAG_BIND,
    TAG_HAND,
    TAG_IMAGE,
    TAG_MAIN,
    TAG_NAME,
    TAG_PIVOT,
    TAG_PREVIEW,
    TAG_PV_STRUCT,
    TAG_STRUCT,
)
from cmfwf.validate import validate_bin
from cmfwf.wfdl import pack_from_dir

SIZE = 466
CX = CY = SIZE // 2  # 233
SS = 4  # 4x supersampling for razor-sharp horological precision

TARGET_YEAR = 2027
MOON_PHASES = 28
MOON_SPRITE_SIZE = 108
MOON_CX, MOON_CY = CX, 354

SUB_L_CX, SUB_L_CY = 109, CY  # 9 o'clock coaxial subdial (Pointer Date + Small Seconds)
SUB_R_CX, SUB_R_CY = 357, CY  # 3 o'clock subdial (Analog Power / Battery %)
SUB_R = 58

FONT_REG = "/usr/share/fonts/truetype/freefont/FreeSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"

# Palette: Obsidian Black Ceramic + Rhodium Silver + Chronograph Red
BLACK = (0, 0, 0, 255)
BEZEL_BG = (7, 8, 10, 255)
BEZEL_RING = (68, 72, 80, 255)
DIAL_DARK = (10, 11, 14, 255)
SUB_BG = (7, 8, 11, 255)
SUB_GROOVE = (20, 22, 27, 255)
SUB_RING = (122, 128, 138, 255)
SILVER_HI = (242, 245, 250, 255)
SILVER_MID = (182, 188, 198, 255)
SILVER_LO = (108, 114, 124, 255)
LUME_WHITE = (244, 247, 240, 255)
TACHY_TEXT = (196, 200, 208, 255)
MICRO_TEXT = (156, 162, 172, 255)
CHRONO_RED = (218, 52, 42, 255)

# AOD palette
AOD_TICK_MAIN = (112, 116, 124, 255)
AOD_TICK_SUB = (62, 65, 72, 255)
AOD_HAND_MATTE = (162, 166, 174, 255)
AOD_HAND_LUME = (186, 190, 184, 255)
AOD_RED = (148, 42, 36, 255)


def _s(v: float) -> float:
    return v * SS


def _draw_radial_bar(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    deg: float,
    r0: float,
    r1: float,
    w0: float,
    w1: float,
    fill: tuple[int, int, int, int],
) -> None:
    rad = math.radians(deg - 90.0)
    ca, sa = math.cos(rad), math.sin(rad)
    px, py = -sa, ca
    x0, y0 = _s(cx + r0 * ca), _s(cy + r0 * sa)
    x1, y1 = _s(cx + r1 * ca), _s(cy + r1 * sa)
    hw0, hw1 = _s(w0) / 2.0, _s(w1) / 2.0
    draw.polygon(
        [
            (x0 - px * hw0, y0 - py * hw0),
            (x0 + px * hw0, y0 + py * hw0),
            (x1 + px * hw1, y1 + py * hw1),
            (x1 - px * hw1, y1 - py * hw1),
        ],
        fill=fill,
    )


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    tracking: float = 0.0,
) -> None:
    widths = [draw.textlength(ch, font=font) for ch in text]
    total_w = sum(widths) + tracking * max(0, len(text) - 1)
    bbox = draw.textbbox((0, 0), text, font=font)
    th = bbox[3] - bbox[1]
    cur_x = x - total_w / 2.0
    cur_y = y - th / 2.0 - bbox[1]
    for ch, w in zip(text, widths):
        draw.text((cur_x, cur_y), ch, font=font, fill=fill)
        cur_x += w + tracking


def moon_age_fraction(year: int, month: int, day: int) -> float:
    """Return astronomical lunar phase fraction in [0.0, 1.0) at 12:00 UTC."""
    ref_new_moon = dt.datetime(2000, 1, 6, 18, 14, 0, tzinfo=dt.timezone.utc)
    target = dt.datetime(year, month, day, 12, 0, 0, tzinfo=dt.timezone.utc)
    days = (target - ref_new_moon).total_seconds() / 86400.0
    synodic = 29.530588853
    return (days % synodic) / synodic


MOON_PHOTO_PATH = REPO_ROOT / "scripts" / "assets" / "moon_full.png"


def _load_lunar_photo_map(size: int) -> list[list[tuple[float, float, float, tuple[int, int, int]]]]:
    """Load real full-moon photograph and map it onto a spherical (nx, ny, nz, rgb) grid."""
    src = Image.open(MOON_PHOTO_PATH).convert("RGB")
    sw, sh = src.size
    spx = src.load()

    # Auto-detect exact lunar disc bounding box
    x0, y0, x1, y1 = sw, sh, 0, 0
    for y in range(sh):
        for x in range(sw):
            r, g, b = spx[x, y]
            if max(r, g, b) > 25:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y

    crop = src.crop((x0, y0, x1 + 1, y1 + 1))

    half = size / 2.0
    rad = half * 0.82  # Crisp lunar orb filling 82% of the 92x92 starry subdial
    orb_diam = max(2, int(round(rad * 2.0)))
    orb_img = crop.resize((orb_diam, orb_diam), Image.Resampling.LANCZOS)
    opx = orb_img.load()
    ox0 = half - orb_diam / 2.0
    oy0 = half - orb_diam / 2.0

    grid: list[list[tuple[float, float, float, tuple[int, int, int]]]] = []
    for y in range(size):
        row: list[tuple[float, float, float, tuple[int, int, int]]] = []
        v = (y + 0.5 - half) / rad
        for x in range(size):
            u = (x + 0.5 - half) / rad
            r2 = u * u + v * v
            if r2 > 1.0:
                row.append((0.0, 0.0, -1.0, (0, 0, 0)))
                continue
            nz = math.sqrt(max(0.0, 1.0 - r2))
            ix = max(0, min(orb_diam - 1, int(x - ox0)))
            iy = max(0, min(orb_diam - 1, int(y - oy0)))
            row.append((u, v, nz, opx[ix, iy]))
        grid.append(row)
    return grid


def render_moonphase_sprites() -> list[Image.Image]:
    """Render 28 photographic 3D-lit lunar phase sprites (92x92) from scripts/assets/moon_full.png."""
    s2 = MOON_SPRITE_SIZE * 2
    grid = _load_lunar_photo_map(s2)
    stars = [
        (0.14, 0.20, 1.1, 210),
        (0.84, 0.18, 1.2, 225),
        (0.88, 0.76, 1.0, 195),
        (0.16, 0.80, 1.1, 200),
        (0.26, 0.10, 0.9, 175),
        (0.74, 0.88, 0.9, 180),
        (0.10, 0.52, 0.85, 165),
        (0.90, 0.46, 0.85, 170),
    ]
    half = s2 / 2.0
    disc_r = half - 1.5
    sprites: list[Image.Image] = []

    for step in range(MOON_PHASES):
        phase = step / MOON_PHASES
        phi = phase * 2.0 * math.pi
        lx, ly, lz = math.sin(phi), -0.08, -math.cos(phi)
        ll = math.sqrt(lx * lx + ly * ly + lz * lz)
        lx, ly, lz = lx / ll, ly / ll, lz / ll

        im = Image.new("RGBA", (s2, s2), (0, 0, 0, 0))
        px = im.load()
        for y in range(s2):
            dy = y + 0.5 - half
            for x in range(s2):
                dx = x + 0.5 - half
                dist = math.hypot(dx, dy)
                if dist > disc_r:
                    continue
                nx, ny, nz, (mr, mg, mb) = grid[y][x]
                if nz < 0.0:
                    sky_a = 255 if dist <= disc_r - 1.5 else int(255 * max(0.0, (disc_r - dist) / 1.5))
                    px[x, y] = (5, 6, 9, sky_a)
                    continue

                # Preserve real photograph detail with crisp spherical lunar terminator
                ndotl = nx * lx + ny * ly + nz * lz
                if ndotl > 0.0:
                    # Smooth terminator transition with slight opposition boost
                    lit = (ndotl ** 0.55) * 0.96 + 0.04
                    gain = 0.08 + 1.04 * lit
                else:
                    # Subtle cool earthshine on the dark hemisphere so orb stays 3D
                    gain = 0.065 + 0.03 * (nz ** 0.8)

                px[x, y] = (
                    int(max(0, min(255, mr * gain))),
                    int(max(0, min(255, mg * gain))),
                    int(max(0, min(255, mb * gain * 1.02))),
                    255,
                )
        sd = ImageDraw.Draw(im)
        for sx, sy, sr, sa in stars:
            ux, uy = sx * s2, sy * s2
            sd.ellipse((ux - sr, uy - sr, ux + sr, uy + sr), fill=(225, 232, 245, sa))
        sprites.append(im.resize((MOON_SPRITE_SIZE, MOON_SPRITE_SIZE), Image.Resampling.LANCZOS))
    return sprites


def _render_base_horology_dial() -> Image.Image:
    """Render 466x466 pixel-accurate watch dial materiality:
      - Glossy black ceramic bezel with diagonal specular reflection
      - Chamfered brushed-steel rehaut step
      - Anisotropic metallic sunburst (bowtie radial reflection + micro-brushing)
      - Recessed 9h, 3h, and 6h subdials with concentric snailing (azurage) & depth shadows
    """
    im = Image.new("RGBA", (SIZE, SIZE), BLACK)
    px = im.load()

    # Precompute subdial centers
    subdials = (
        (float(SUB_L_CX), float(SUB_L_CY), float(SUB_R), True),
        (float(SUB_R_CX), float(SUB_R_CY), float(SUB_R), True),
        (float(MOON_CX), float(MOON_CY), float(SUB_R), False),
    )

    # Light direction from upper-left (~10:30 o'clock = -135 deg)
    light_ang = math.radians(-135.0)
    lx, ly = math.cos(light_ang), math.sin(light_ang)

    for y in range(SIZE):
        dy = y + 0.5 - CY
        for x in range(SIZE):
            dx = x + 0.5 - CX
            r = math.hypot(dx, dy)
            if r > 233.5:
                continue

            ang = math.atan2(dy, dx)
            # Directional dot against upper-left studio light
            dir_l = (dx * lx + dy * ly) / (r + 1e-6)

            # --- Full-Bleed Sunburst Dial Plane (r <= 233) ---
            # 1. Anisotropic metallic sunburst (classic bowtie reflection + fine radial micro-grain)
            bowtie = (math.cos(2.0 * (ang - math.radians(-128.0))) * 0.5 + 0.5) ** 2.2
            # Subtle radial micro-brushing streaks (deterministic angular harmonics)
            brush = (
                0.5
                + 0.25 * math.sin(ang * 97.0 + r * 0.04)
                + 0.15 * math.cos(ang * 211.0)
                + 0.10 * math.sin(ang * 347.0)
            )
            radial_falloff = 1.0 - 0.35 * ((r / 230.0) ** 2)
            base = 9.0 + (22.0 * bowtie + 4.5 * brush) * radial_falloff

            # 2. Stepped Speedmaster outer minute track (pie-pan recess at r = 210..230)
            if r >= 210.0:
                if r > 226.0:
                    base *= 0.62 + 0.38 * max(0.0, (230.0 - r) / 4.0)
                else:
                    base *= 0.86
                # Fine metallic step highlight right at r = 210.8
                if r < 212.2:
                    step_hi = max(0.0, 1.0 - abs(r - 210.8) / 1.2)
                    base += step_hi * (14.0 + 14.0 * max(-0.5, dir_l))

            # Crisp chamfered metallic outer chapter rim at r = 229.5..232.8
            if r >= 229.2:
                rim = max(0.0, 1.0 - abs(r - 231.0) / 1.6)
                spec = 0.50 + 0.50 * dir_l
                base += rim * (38.0 + 52.0 * spec)

            # 3. Check recessed subdials (9h, 3h, 6h)
            for scx, scy, sr, has_snailing in subdials:
                sdx = x + 0.5 - scx
                sdy = y + 0.5 - scy
                sd = math.hypot(sdx, sdy)
                if sd <= sr + 2.2:
                    s_dir = (sdx * lx + sdy * ly) / (sd + 1e-6)
                    if sd >= sr - 1.6:
                        # Polished beveled metallic subdial surround ring (3D light/shadow)
                        ring_w = max(0.0, 1.0 - abs(sd - (sr + 0.1)) / 2.0)
                        ring_lum = 72.0 + 108.0 * (s_dir * 0.5 + 0.5)
                        base = base * (1.0 - ring_w) + ring_lum * ring_w
                    elif has_snailing:
                        # Recessed concentric snailing (azurage / 唱片纹)
                        s_ang = math.atan2(sdy, sdx)
                        s_bow = (math.cos(2.0 * (s_ang - math.radians(-128.0))) * 0.5 + 0.5) ** 1.8
                        groove = 0.5 + 0.5 * math.sin(sd * 2.65)
                        base = 6.5 + 11.5 * s_bow + 5.5 * groove * (0.45 + 0.55 * s_bow)
                        # Inner recessed drop-shadow along the upper-left wall (true 3D cavity)
                        if sd > sr - 5.5:
                            wall_t = (sd - (sr - 5.5)) / 3.9
                            shadow_side = max(0.0, -s_dir)
                            base *= 1.0 - 0.52 * wall_t * (0.35 + 0.65 * shadow_side)
                    else:
                        # Deep recessed 6h moonphase cavity
                        base = 5.0
                    break

            r_c = int(max(0, min(255, base)))
            g_c = int(max(0, min(255, base * 1.02)))
            b_c = int(max(0, min(255, base * 1.07)))
            px[x, y] = (r_c, g_c, b_c, 255)

    return im


def _draw_applied_index(
    draw: ImageDraw.ImageDraw,
    deg: float,
    r0: float,
    r1: float,
    w0: float,
    w1: float,
    *,
    with_lume: bool = True,
) -> None:
    """Draw a 3D faceted polished rhodium-silver applied hour index with soft cast shadow."""
    rad = math.radians(deg - 90.0)
    ca, sa = math.cos(rad), math.sin(rad)
    px, py = -sa, ca

    def pt(r: float, off: float, sx: float = 0.0, sy: float = 0.0) -> tuple[float, float]:
        return (_s(CX + r * ca + off * px + sx), _s(CY + r * sa + off * py + sy))

    hw0, hw1 = w0 / 2.0, w1 / 2.0
    # Cast shadow toward lower-right
    draw.polygon(
        [
            pt(r0, -hw0, 1.4, 1.6),
            pt(r0, hw0, 1.4, 1.6),
            pt(r1, hw1, 1.4, 1.6),
            pt(r1, -hw1, 1.4, 1.6),
        ],
        fill=(0, 0, 0, 145),
    )
    # Left polished facet (brighter) & right bevel facet (darker metallic)
    draw.polygon([pt(r0, -hw0), pt(r0, 0.0), pt(r1, 0.0), pt(r1, -hw1)], fill=SILVER_HI)
    draw.polygon([pt(r0, 0.0), pt(r0, hw0), pt(r1, hw1), pt(r1, 0.0)], fill=SILVER_LO)
    # Bright inner chamfer tip
    draw.polygon([pt(r0, -hw0), pt(r0, hw0), pt(r0 + 2.2, hw0 * 0.7), pt(r0 + 2.2, -hw0 * 0.7)], fill=SILVER_HI)
    if with_lume:
        # Recessed Super-LumiNova center bar
        draw.polygon(
            [
                pt(r0 + 2.4, -hw0 * 0.46),
                pt(r0 + 2.4, hw0 * 0.46),
                pt(r1 - 2.0, hw1 * 0.46),
                pt(r1 - 2.0, -hw1 * 0.46),
            ],
            fill=LUME_WHITE,
        )


def render_main_bg() -> tuple[Image.Image, Image.Image]:
    """Render 466x466 Black Speedmaster Moonphase dial with real watch materiality.

    Returns (main_bg_with_text, main_bg_without_text_or_numbers) so AOD can preserve
    the full dial architecture while staying completely free of numbers and text.
    """
    base_img = _render_base_horology_dial()

    W = SIZE * SS
    gfx_overlay = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    txt_overlay = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(gfx_overlay)
    tdraw = ImageDraw.Draw(txt_overlay)

    # 1. 1/5th-second precision track (r = 214..226)
    for step in range(300):
        deg = step * 1.2
        if step % 25 == 0:
            continue
        if step % 5 == 0:
            _draw_radial_bar(gdraw, CX, CY, deg, 214.0, 226.0, 1.5, 1.5, SILVER_MID)
        else:
            _draw_radial_bar(gdraw, CX, CY, deg, 219.2, 226.0, 0.85, 0.85, (92, 96, 106, 255))

    # 2. 3D Applied faceted Rhodium-Silver baton hour indices
    for h in range(12):
        deg = h * 30.0
        if h == 0:
            _draw_applied_index(gdraw, -1.55, 190.0, 224.0, 2.8, 3.7, with_lume=False)
            _draw_applied_index(gdraw, 1.55, 190.0, 224.0, 2.8, 3.7, with_lume=False)
            for d_off in (-4.2, 4.2):
                rad = math.radians(d_off - 90.0)
                dx, dy = _s(CX + 217.5 * math.cos(rad)), _s(CY + 217.5 * math.sin(rad))
                dr = _s(2.5)
                gdraw.ellipse((dx - dr + _s(0.9), dy - dr + _s(0.9), dx + dr + _s(0.9), dy + dr + _s(0.9)), fill=(0, 0, 0, 140))
                gdraw.ellipse((dx - dr, dy - dr, dx + dr, dy + dr), fill=LUME_WHITE)
        elif h == 6:
            _draw_applied_index(gdraw, deg, 215.5, 225.0, 3.4, 4.0, with_lume=False)
        elif h in (3, 9):
            _draw_applied_index(gdraw, deg, 213.5, 225.0, 3.3, 4.0, with_lume=True)
        else:
            _draw_applied_index(gdraw, deg, 190.0, 224.0, 3.0, 5.2, with_lume=True)

    # 3. Upper-dial horological wordmark (normal dial only)
    f_title = ImageFont.truetype(FONT_BOLD, int(_s(13.0)))
    f_sub = ImageFont.truetype(FONT_REG, int(_s(9.6)))
    _draw_centered_text(tdraw, _s(CX), _s(104), "LUNARMASTER", f_title, SILVER_HI, tracking=_s(2.8))
    _draw_centered_text(tdraw, _s(CX), _s(122), "SYNODIC 29.5D", f_sub, MICRO_TEXT, tracking=_s(2.5))

    # 4A. 9 O'clock Coaxial Subdial markings: Outer 1..31 Pointer Date + Inner 60/20/40 Small Seconds
    r_sec_ring = _s(36.5)
    gdraw.ellipse(
        (_s(SUB_L_CX) - r_sec_ring, _s(SUB_L_CY) - r_sec_ring, _s(SUB_L_CX) + r_sec_ring, _s(SUB_L_CY) + r_sec_ring),
        outline=(64, 68, 78, 255),
        width=max(1, int(_s(1.0))),
    )
    f_date_num = ImageFont.truetype(FONT_BOLD, int(_s(10.0)))
    labeled_days = {31, 5, 10, 15, 20, 25}
    for d_val in range(1, 32):
        deg = (d_val / 31.0) * 360.0
        rad = math.radians(deg - 90.0)
        ca, sa = math.cos(rad), math.sin(rad)
        if d_val in labeled_days:
            _draw_radial_bar(gdraw, SUB_L_CX, SUB_L_CY, deg, 52.5, 56.2, 1.5, 1.5, SILVER_HI)
            tx = _s(SUB_L_CX + 45.2 * ca)
            ty = _s(SUB_L_CY + 45.2 * sa)
            col = CHRONO_RED if d_val == 31 else SILVER_HI
            _draw_centered_text(tdraw, tx, ty, str(d_val), f_date_num, col)
        else:
            _draw_radial_bar(gdraw, SUB_L_CX, SUB_L_CY, deg, 52.0, 56.0, 1.0, 1.0, SILVER_LO)

    f_sec_num = ImageFont.truetype(FONT_REG, int(_s(8.5)))
    for k in range(12):
        deg = k * 30.0
        is_major = k in (0, 4, 8)
        _draw_radial_bar(
            gdraw, SUB_L_CX, SUB_L_CY, deg,
            31.5 if is_major else 33.2, 36.0,
            1.25 if is_major else 0.85, 1.25 if is_major else 0.85,
            SILVER_MID if is_major else SILVER_LO,
        )
    for sec_lbl, deg in (("60", 0.0), ("20", 120.0), ("40", 240.0)):
        rad = math.radians(deg - 90.0)
        _draw_centered_text(
            tdraw,
            _s(SUB_L_CX + 23.5 * math.cos(rad)),
            _s(SUB_L_CY + 23.5 * math.sin(rad)),
            sec_lbl,
            f_sec_num,
            MICRO_TEXT,
        )

    # 4B. 3 O'clock Subdial markings: Analog Power / Battery Gauge (0..100%)
    r_arc = _s(53.8)
    gdraw.arc(
        (_s(SUB_R_CX) - r_arc, _s(SUB_R_CY) - r_arc, _s(SUB_R_CX) + r_arc, _s(SUB_R_CY) + r_arc),
        start=-90,
        end=-18,
        fill=CHRONO_RED,
        width=max(1, int(_s(2.8))),
    )
    f_pwr_num = ImageFont.truetype(FONT_BOLD, int(_s(10.6)))
    f_pwr_lbl = ImageFont.truetype(FONT_BOLD, int(_s(8.8)))
    for k in range(20):
        pct = k * 5
        deg = pct * 3.6
        is_card = pct % 25 == 0
        is_low = 0 < pct <= 20
        col = CHRONO_RED if is_low else (SILVER_HI if is_card else SILVER_LO)
        _draw_radial_bar(
            gdraw, SUB_R_CX, SUB_R_CY, deg,
            48.0 if is_card else 51.0, 56.0,
            1.75 if is_card else 1.05, 1.75 if is_card else 1.05,
            col,
        )
    for lbl, deg in (("100", 0.0), ("25", 90.0), ("50", 180.0), ("75", 270.0)):
        rad = math.radians(deg - 90.0)
        r_txt = 37.0 if lbl != "100" else 37.5
        _draw_centered_text(
            tdraw,
            _s(SUB_R_CX + r_txt * math.cos(rad)),
            _s(SUB_R_CY + r_txt * math.sin(rad)),
            lbl,
            f_pwr_num,
            SILVER_HI,
        )
    _draw_centered_text(tdraw, _s(SUB_R_CX), _s(SUB_R_CY + 17.0), "POWER", f_pwr_lbl, MICRO_TEXT, tracking=_s(1.4))

    dial_notext = base_img.copy()
    dial_notext.alpha_composite(gfx_overlay.resize((SIZE, SIZE), Image.Resampling.LANCZOS))

    dial_full = dial_notext.copy()
    dial_full.alpha_composite(txt_overlay.resize((SIZE, SIZE), Image.Resampling.LANCZOS))
    return dial_full, dial_notext


def render_aod_bg(main_bg: Image.Image) -> Image.Image:
    """Render dimmed full-dial AMOLED AOD background (keeps bezel, indices, and subdial
    markings at low luminance while crushing dark dial tones to pure black #000000
    and leaving the 6 o'clock moonphase aperture empty)."""
    out = Image.new("RGBA", main_bg.size, BLACK)
    src_px = main_bg.load()
    dst_px = out.load()

    for y in range(SIZE):
        for x in range(SIZE):
            r, g, b, a = src_px[x, y]
            # Crush low sunburst/bezel tones cleanly to pure AMOLED black to save power
            mx = max(r, g, b)
            if mx <= 26:
                dst_px[x, y] = (0, 0, 0, 255)
                continue
            # Preserve subtle dial markings, bezel numerals, indices & subdial rings at ~44% brightness
            scale = 0.44
            nr = int((r - 22) * scale)
            ng = int((g - 22) * scale)
            nb = int((b - 22) * scale)
            dst_px[x, y] = (max(0, nr), max(0, ng), max(0, nb), 255)

    return out


def render_pointer_date_hand() -> tuple[Image.Image, int, int]:
    """Render authentic Speedmaster 9h Pointer Date hand with red crescent tip."""
    w, h = 16, 56
    px, py = 8, 46  # 46 px forward to outer 1..31 ring, 10 px tail
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    # Slender silver stem
    d.polygon(
        [
            (cx - _s(0.85), _s(py - 37.5)),
            (cx + _s(0.85), _s(py - 37.5)),
            (cx + _s(1.2), _s(py + 7.5)),
            (cx - _s(1.2), _s(py + 7.5)),
        ],
        fill=SILVER_MID,
    )
    # Iconic Omega red crescent / pointer tip framing the date numeral
    tip_cy = _s(py - 41.0)
    r_out = _s(4.0)
    d.ellipse((cx - r_out, tip_cy - r_out, cx + r_out, tip_cy + r_out), fill=CHRONO_RED)
    # Cut upper crescent bite so it points crisply outward
    r_cut = _s(2.8)
    d.ellipse((cx - r_cut, tip_cy - _s(2.2) - r_cut, cx + r_cut, tip_cy - _s(2.2) + r_cut), fill=(0, 0, 0, 0))

    # Hub ring
    hr = _s(3.8)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_small_seconds_hand() -> tuple[Image.Image, int, int]:
    """Render crisp silver 9h Small Seconds hand (coaxial with Pointer Date)."""
    w, h = 14, 50
    px, py = 7, 38  # 38 px forward to inner 60/20/40 ring, 12 px tail
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    # Subtle dark shadow halo so it reads clearly over the coaxial date hand
    d.polygon(
        [
            (cx - _s(1.5), _s(py - 34.5)),
            (cx + _s(1.5), _s(py - 34.5)),
            (cx + _s(2.3), _s(py + 9.5)),
            (cx - _s(2.3), _s(py + 9.5)),
        ],
        fill=(0, 0, 0, 175),
    )
    # Tapered polished rhodium-silver subdial needle
    d.polygon(
        [
            (cx - _s(0.7), _s(py - 34.0)),
            (cx + _s(0.7), _s(py - 34.0)),
            (cx + _s(1.6), _s(py + 9.0)),
            (cx - _s(1.6), _s(py + 9.0)),
        ],
        fill=SILVER_HI,
    )
    hr = _s(3.8)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)
    pr = _s(1.4)
    d.ellipse((cx - pr, _s(py) - pr, cx + pr, _s(py) + pr), fill=BLACK)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


DATE_FRAME_SIZE = 114
BATT_FRAME_SIZE = 104
BATT_UNIQUE_FRAMES = 20  # Every 5% (0, 5, ..., 95; 100 wraps to 0° / 12 o'clock)


def _bake_rotated_hand_frames(
    hand_hi: Image.Image,
    px: int,
    py: int,
    frame_size: int,
    angles_cw_deg: list[float],
) -> list[Image.Image]:
    """Place a supersampled upright hand at canvas center, rotate for each CW angle, and downsample."""
    hi_size = frame_size * SS
    base = Image.new("RGBA", (hi_size, hi_size), (0, 0, 0, 0))
    paste_x = hi_size // 2 - px * SS
    paste_y = hi_size // 2 - py * SS
    base.paste(hand_hi, (paste_x, paste_y), hand_hi)

    frames: list[Image.Image] = []
    for deg in angles_cw_deg:
        if abs(deg % 360.0) < 1e-6:
            rot = base
        else:
            rot = base.rotate(-deg, resample=Image.Resampling.BICUBIC)
        frames.append(rot.resize((frame_size, frame_size), Image.Resampling.LANCZOS))
    return frames


def render_pointer_date_frames() -> list[Image.Image]:
    """Render 31 pre-rotated frames (day 1..31) for the 9h Pointer Date needle."""
    w, h = 16, 66
    px, py = 8, 54
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    d.polygon(
        [
            (cx - _s(1.0), _s(py - 44.5)),
            (cx + _s(1.0), _s(py - 44.5)),
            (cx + _s(1.4), _s(py + 9.0)),
            (cx - _s(1.4), _s(py + 9.0)),
        ],
        fill=SILVER_MID,
    )
    tip_cy = _s(py - 48.5)
    r_out = _s(4.6)
    d.ellipse((cx - r_out, tip_cy - r_out, cx + r_out, tip_cy + r_out), fill=CHRONO_RED)
    r_cut = _s(3.2)
    d.ellipse((cx - r_cut, tip_cy - _s(2.5) - r_cut, cx + r_cut, tip_cy - _s(2.5) + r_cut), fill=(0, 0, 0, 0))
    hr = _s(4.4)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)

    angles = [(day / 31.0) * 360.0 for day in range(1, 32)]
    return _bake_rotated_hand_frames(img, px, py, DATE_FRAME_SIZE, angles)


def render_battery_frames() -> list[Image.Image]:
    """Render 20 pre-rotated frames (0%, 5%, ..., 95%) for the 3h analog Battery needle."""
    w, h = 16, 62
    px, py = 8, 50
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    d.polygon(
        [
            (cx, _s(py - 47.5)),
            (cx + _s(2.6), _s(py - 31.0)),
            (cx + _s(2.0), _s(py + 9.5)),
            (cx - _s(2.0), _s(py + 9.5)),
            (cx - _s(2.6), _s(py - 31.0)),
        ],
        fill=SILVER_HI,
    )
    d.polygon(
        [
            (cx, _s(py - 47.5)),
            (cx + _s(1.5), _s(py - 38.0)),
            (cx - _s(1.5), _s(py - 38.0)),
        ],
        fill=CHRONO_RED,
    )
    hr = _s(4.2)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)
    pr = _s(1.5)
    d.ellipse((cx - pr, _s(py) - pr, cx + pr, _s(py) + pr), fill=BLACK)

    angles = [(k / BATT_UNIQUE_FRAMES) * 360.0 for k in range(BATT_UNIQUE_FRAMES)]
    return _bake_rotated_hand_frames(img, px, py, BATT_FRAME_SIZE, angles)


def render_baton_hand(
    *,
    w: int,
    h: int,
    px: int,
    py: int,
    length: float,
    tail: float,
    half_w: float,
    aod: bool = False,
    with_hub_cap: bool = False,
) -> tuple[Image.Image, int, int]:
    """Render Speedmaster rhodium-silver baton hand with pointed tip & luminous strip."""
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def pt(along: float, perp: float) -> tuple[float, float]:
        return (_s(px + perp), _s(py - along))

    tip = pt(length, 0)
    shoulder_r = pt(length - 14.0, half_w)
    shoulder_l = pt(length - 14.0, -half_w)
    base_r = pt(-tail, half_w * 0.72)
    base_l = pt(-tail, -half_w * 0.72)
    poly = [tip, shoulder_r, base_r, base_l, shoulder_l]

    if aod:
        d.polygon(
            [
                pt(length + 1.2, 0),
                pt(length - 14.0, half_w + 1.2),
                pt(-tail - 1.2, half_w * 0.72 + 1.0),
                pt(-tail - 1.2, -half_w * 0.72 - 1.0),
                pt(length - 14.0, -half_w - 1.2),
            ],
            fill=(0, 0, 0, 190),
        )
        d.polygon(poly, fill=AOD_HAND_MATTE)
        lw = half_w * 0.42
        d.rectangle((_s(px - lw), _s(py - (length - 18.0)), _s(px + lw), _s(py - 18.0)), fill=AOD_HAND_LUME)
        if with_hub_cap:
            hr = _s(7.2)
            d.ellipse((_s(px) - hr, _s(py) - hr, _s(px) + hr, _s(py) + hr), fill=AOD_HAND_MATTE)
            pr = _s(2.4)
            d.ellipse((_s(px) - pr, _s(py) - pr, _s(px) + pr, _s(py) + pr), fill=AOD_RED)
    else:
        d.polygon(
            [
                pt(length + 1.5, 0),
                pt(length - 14.0, half_w + 1.5),
                pt(-tail - 1.5, half_w * 0.72 + 1.2),
                pt(-tail - 1.5, -half_w * 0.72 - 1.2),
                pt(length - 14.0, -half_w - 1.5),
            ],
            fill=(0, 0, 0, 185),
        )
        d.polygon([tip, shoulder_r, base_r, pt(-tail, 0)], fill=SILVER_HI)
        d.polygon([tip, pt(-tail, 0), base_l, shoulder_l], fill=SILVER_MID)
        lw = half_w * 0.44
        d.rectangle((_s(px - lw), _s(py - (length - 16.0)), _s(px + lw), _s(py - 16.0)), fill=LUME_WHITE)
        hr = _s(7.8)
        d.ellipse((_s(px) - hr, _s(py) - hr, _s(px) + hr, _s(py) + hr), fill=SILVER_HI)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_second_hand() -> tuple[Image.Image, int, int]:
    """Render Speedmaster chronograph sweep second hand with red-accented tip."""
    w, h = 22, 274
    px, py = 11, 220
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    d.polygon(
        [
            (cx - _s(0.95), _s(py - 217)),
            (cx + _s(0.95), _s(py - 217)),
            (cx + _s(1.65), _s(py + 42)),
            (cx - _s(1.65), _s(py + 42)),
        ],
        fill=SILVER_HI,
    )
    d.polygon(
        [
            (cx - _s(0.95), _s(py - 217)),
            (cx + _s(0.95), _s(py - 217)),
            (cx + _s(1.15), _s(py - 176)),
            (cx - _s(1.15), _s(py - 176)),
        ],
        fill=CHRONO_RED,
    )
    cw_r = _s(3.8)
    d.ellipse((cx - cw_r, _s(py + 42) - cw_r, cx + cw_r, _s(py + 42) + cw_r), fill=SILVER_MID)

    hr = _s(6.8)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)
    pr = _s(2.6)
    d.ellipse((cx - pr, _s(py) - pr, cx + pr, _s(py) + pr), fill=BLACK)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def _make_bind_eq(source_id: int, value: int) -> str:
    return bytes(
        [
            1,
            source_id & 0xFF,
            1,
            value & 0xFF,
            (value >> 8) & 0xFF,
            (value >> 16) & 0xFF,
        ]
    ).hex()


def build_moonphase_project() -> Path:
    out_dir = REPO_ROOT / "watchfaces" / "Moonphase"
    assets_dir = out_dir / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    main_bg, main_bg_notext = render_main_bg()
    aod_bg = render_aod_bg(main_bg_notext)
    moon_sprites = render_moonphase_sprites()

    date_frames_imgs = render_pointer_date_frames()
    ssec_hand, ss_px, ss_py = render_small_seconds_hand()
    batt_frames_imgs = render_battery_frames()

    hour_hand, h_px, h_py = render_baton_hand(
        w=26, h=176, px=13, py=146, length=142, tail=26, half_w=5.4, aod=False
    )
    min_hand, m_px, m_py = render_baton_hand(
        w=22, h=240, px=11, py=204, length=200, tail=31, half_w=4.0, aod=False
    )
    sec_hand, s_px, s_py = render_second_hand()

    aod_hour, ah_px, ah_py = render_baton_hand(
        w=26, h=176, px=13, py=146, length=142, tail=26, half_w=5.2, aod=True, with_hub_cap=False
    )
    aod_min, am_px, am_py = render_baton_hand(
        w=22, h=240, px=11, py=204, length=200, tail=31, half_w=3.8, aod=True, with_hub_cap=True
    )

    placeholder_thumb = Image.new("RGB", (270, 270), (0, 0, 0))

    resources_spec: list[tuple[str, int, Image.Image]] = [
        ("000_main_preview.png", CF_RGB565, placeholder_thumb),
        ("001_main_bg.png", CF_RGB565_A8, main_bg),
    ]

    moon_start = len(resources_spec)
    for i, im in enumerate(moon_sprites):
        resources_spec.append((f"{len(resources_spec):03d}_moon_phase_{i:02d}.png", CF_RGB565_A8, im))

    date_start = len(resources_spec)
    for d_idx, im in enumerate(date_frames_imgs, start=1):
        resources_spec.append((f"{len(resources_spec):03d}_sub_date_{d_idx:02d}.png", CF_RGB565_A8, im))

    ssec_hand_idx = len(resources_spec)
    resources_spec.append((f"{ssec_hand_idx:03d}_sub_hand_seconds.png", CF_RGB565_A8, ssec_hand))

    batt_start = len(resources_spec)
    for b_idx, im in enumerate(batt_frames_imgs):
        resources_spec.append((f"{len(resources_spec):03d}_sub_batt_{b_idx * 5:02d}.png", CF_RGB565_A8, im))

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
    enc = b"Moonphase"
    nb[: len(enc)] = enc
    nb[15] = 0x0A

    def make_meta(src_id: int, max_val: int) -> str:
        m = bytearray(14)
        m[9] = src_id & 0xFF
        m[11] = max_val & 0xFF
        m[12] = (max_val >> 8) & 0xFF
        m[13] = (max_val >> 16) & 0xFF
        return bytes(m).hex()

    moon_x = MOON_CX - MOON_SPRITE_SIZE // 2
    moon_y = MOON_CY - MOON_SPRITE_SIZE // 2
    moon_layers: list[dict] = []
    for month in range(1, 13):
        max_days = calendar.monthrange(TARGET_YEAR, month)[1]
        day_frames: list[int] = [moon_start]
        for day in range(1, 32):
            clamped_day = min(day, max_days)
            frac = moon_age_fraction(TARGET_YEAR, month, clamped_day)
            phase_idx = int(round(frac * MOON_PHASES)) % MOON_PHASES
            day_frames.append(moon_start + phase_idx)
        moon_layers.append(
            {
                "tag": TAG_IMAGE,
                "subs": [
                    {
                        "tag": TAG_STRUCT,
                        "x": moon_x,
                        "y": moon_y,
                        "meta": make_meta(0x17, 31),
                        "refType": 0x01,
                        "images": day_frames,
                    },
                    {"tag": TAG_BIND, "hex": _make_bind_eq(0x16, month)},
                ],
            }
        )

    # 32-entry table for day 0..31 -> exact pre-rotated pointer date sprite (index 0 -> day 31)
    date_frame_table = [date_start + 30] + [date_start + d for d in range(31)]
    # 101-entry table for battery 0..100% -> pre-rotated battery needle sprite (every 5%, 0..95; 100 wraps to 0°)
    # Using 101 entries ensures idx == battery under both (v % N) and (v * (N - 1) / 100) firmware indexing.
    batt_frame_table = [
        batt_start + (int(round(pct / 5.0)) % BATT_UNIQUE_FRAMES) for pct in range(101)
    ]

    main_subs: list[dict] = [
        {"tag": TAG_NAME, "text": "Moonphase"},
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
        *moon_layers,
        # 9 o'clock Coaxial Hand 1: Pointer Date (0x17, pre-rotated TAG_IMAGE frame sheet for native firmware support)
        {
            "tag": TAG_IMAGE,
            "subs": [
                {
                    "tag": TAG_STRUCT,
                    "x": SUB_L_CX - DATE_FRAME_SIZE // 2,
                    "y": SUB_L_CY - DATE_FRAME_SIZE // 2,
                    "meta": make_meta(0x17, 31),
                    "refType": 0x01,
                    "images": date_frame_table,
                }
            ],
        },
        # 9 o'clock Coaxial Hand 2: Small Seconds (0x12, native clock hand)
        {
            "tag": TAG_HAND,
            "subs": [
                {
                    "tag": TAG_STRUCT,
                    "x": SUB_L_CX - ss_px,
                    "y": SUB_L_CY - ss_py,
                    "meta": make_meta(0x12, 60),
                    "refType": 0x61,
                    "images": [ssec_hand_idx],
                },
                {"tag": TAG_PIVOT, "flag": 1, "pivotX": ss_px, "pivotY": ss_py},
            ],
        },
        # 3 o'clock Analog Battery Needle (0x24, 101-entry TAG_IMAGE frame sheet for native firmware support)
        {
            "tag": TAG_IMAGE,
            "subs": [
                {
                    "tag": TAG_STRUCT,
                    "x": SUB_R_CX - BATT_FRAME_SIZE // 2,
                    "y": SUB_R_CY - BATT_FRAME_SIZE // 2,
                    "meta": make_meta(0x24, 100),
                    "refType": 0x01,
                    "images": batt_frame_table,
                }
            ],
        },
        # Main hands (hour, minute, sweep second)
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
    ]

    screens = [
        {"tag": TAG_MAIN, "subs": main_subs},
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
        "name": "Moonphase",
        "nameRaw": bytes(nb).hex(),
        "version": 1,
        "screens": screens,
        "resources": res_manifest,
    }
    (out_dir / "face.json").write_text(
        json.dumps(face_doc, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Preview on 2027-01-18 10:09:37 (Date hand -> 18, Small seconds -> 37, Battery -> 85%, Waxing Gibbous)
    sim = SimState(hour=10, minute=9, second=37, year=2027, month=1, day=18, weekday=1, battery=85)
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

    out_bin = out_dir / "Moonphase.bin"
    binary = pack_from_dir(out_dir, out_bin, auto_preview=False, validate=True, device="watch_3_pro")
    report = validate_bin(binary, device="watch_3_pro")
    assert report.ok, f"Validation failed: {report.errors}"

    print(f"Built {out_dir}")
    print(f"Packed {out_bin} ({len(binary):,} bytes, {report.resource_count} resources)")
    for sb in report.screen_budgets:
        print(f"  RAM ({sb.screen_name}): {sb.decoded_bytes / 1e6:.2f} MB / 5.0 MB")
    return out_bin


if __name__ == "__main__":
    build_moonphase_project()
