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
MOON_SPRITE_SIZE = 92
MOON_CX, MOON_CY = CX, 336

SUB_L_CX, SUB_L_CY = 128, CY  # 9 o'clock coaxial subdial (Pointer Date + Small Seconds)
SUB_R_CX, SUB_R_CY = 338, CY  # 3 o'clock subdial (Analog Power / Battery %)
SUB_R = 49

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


def _build_lunar_albedo_map(size: int) -> list[list[tuple[float, float, float, float]]]:
    maria = [
        (-0.36, -0.18, 0.44, 0.52, 0.34),
        (-0.18, -0.36, 0.32, 0.28, 0.30),
        (0.18, -0.30, 0.22, 0.22, 0.28),
        (0.32, -0.04, 0.26, 0.24, 0.32),
        (0.46, 0.14, 0.18, 0.20, 0.26),
        (0.54, -0.18, 0.14, 0.12, 0.28),
        (-0.18, 0.18, 0.22, 0.18, 0.22),
        (-0.44, 0.22, 0.15, 0.14, 0.22),
        (0.06, -0.52, 0.28, 0.10, 0.20),
    ]
    craters = [
        (-0.10, 0.62, 0.085, 0.24, 0.12),
        (-0.26, -0.10, 0.075, 0.22, 0.10),
        (-0.48, -0.12, 0.055, 0.18, 0.08),
        (-0.12, -0.58, 0.060, 0.14, 0.14),
        (0.30, 0.36, 0.065, 0.15, 0.10),
        (0.04, 0.28, 0.055, 0.12, 0.10),
        (-0.34, 0.44, 0.050, 0.14, 0.09),
        (0.18, -0.02, 0.045, 0.13, 0.08),
        (0.42, 0.40, 0.048, 0.12, 0.08),
        (-0.04, -0.22, 0.042, 0.11, 0.08),
    ]

    half = size / 2.0
    rad = half * 0.80
    grid: list[list[tuple[float, float, float, float]]] = []

    for y in range(size):
        row: list[tuple[float, float, float, float]] = []
        v = (y + 0.5 - half) / rad
        for x in range(size):
            u = (x + 0.5 - half) / rad
            r2 = u * u + v * v
            if r2 > 1.0:
                row.append((0.0, 0.0, -1.0, 0.0))
                continue
            nz = math.sqrt(max(0.0, 1.0 - r2))
            alb = 0.84 + (
                0.045 * math.sin(u * 13.7 + v * 9.3) * math.cos(u * 7.1 - v * 15.2)
                + 0.032 * math.sin(u * 29.3 - v * 23.1)
                + 0.022 * math.cos(u * 47.0 + v * 41.0)
            )
            for mu, mv, rx, ry, depth in maria:
                d2 = ((u - mu) / rx) ** 2 + ((v - mv) / ry) ** 2
                if d2 < 1.35:
                    alb -= depth * math.exp(-2.2 * d2)
            for cu, cv, cr, rim_b, flr_d in craters:
                dist = math.hypot(u - cu, v - cv)
                if dist < cr * 1.6:
                    if dist < cr * 0.72:
                        alb -= flr_d * (1.0 - (dist / (cr * 0.72)) ** 2)
                    else:
                        alb += rim_b * math.exp(-((dist - cr * 0.92) / (cr * 0.25)) ** 2)
            tu, tv = u + 0.10, v - 0.62
            tr = math.hypot(tu, tv)
            if 0.08 < tr < 0.52:
                ang = math.atan2(tv, tu)
                alb += 0.08 * (max(0.0, math.cos(ang * 5.0 + 0.6)) ** 6) * (1.0 - tr / 0.52)
            row.append((u, v, nz, max(0.24, min(1.0, alb))))
        grid.append(row)
    return grid


def render_moonphase_sprites() -> list[Image.Image]:
    """Render 28 photorealistic black-and-silver Speedmaster lunar phase sprites (92x92)."""
    s2 = MOON_SPRITE_SIZE * 2
    grid = _build_lunar_albedo_map(s2)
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
                nx, ny, nz, alb = grid[y][x]
                if nz < 0.0:
                    sky_a = 255 if dist <= disc_r - 1.5 else int(255 * max(0.0, (disc_r - dist) / 1.5))
                    px[x, y] = (5, 6, 9, sky_a)
                    continue
                ndotl = nx * lx + ny * ly + nz * lz
                if ndotl > 0.0:
                    lit = (ndotl ** 0.72) * 0.94 + 0.06
                    lum = alb * (0.09 + 0.91 * lit)
                else:
                    lum = alb * (0.055 + 0.035 * (nz ** 0.8))
                px[x, y] = (
                    int(max(0, min(255, lum * 244))),
                    int(max(0, min(255, lum * 246))),
                    int(max(0, min(255, lum * 252))),
                    255,
                )
        sd = ImageDraw.Draw(im)
        for sx, sy, sr, sa in stars:
            ux, uy = sx * s2, sy * s2
            sd.ellipse((ux - sr, uy - sr, ux + sr, uy + sr), fill=(225, 232, 245, sa))
        sprites.append(im.resize((MOON_SPRITE_SIZE, MOON_SPRITE_SIZE), Image.Resampling.LANCZOS))
    return sprites


def render_main_bg() -> Image.Image:
    """Render 466x466 Black Speedmaster Moonphase dial with authentic 9h & 3h analog subdials."""
    W = SIZE * SS
    img = Image.new("RGBA", (W, W), BLACK)
    draw = ImageDraw.Draw(img)

    # 1. Outer matte obsidian ceramic bezel (r = 192..233)
    draw.ellipse((0, 0, W - 1, W - 1), fill=BEZEL_BG)

    r_bez = _s(192)
    draw.ellipse(
        (_s(CX) - r_bez, _s(CY) - r_bez, _s(CX) + r_bez, _s(CY) + r_bez),
        fill=DIAL_DARK,
        outline=BEZEL_RING,
        width=max(1, int(_s(1.6))),
    )

    # Subtle radial sunburst depth on black dial
    for step in range(28):
        frac = step / 27.0
        rr = _s(190.0 * (1.0 - frac * 0.85))
        c = max(8, min(20, int(9 + 11 * (1.0 - abs(frac - 0.35) * 1.4))))
        draw.ellipse((_s(CX) - rr, _s(CY) - rr, _s(CX) + rr, _s(CY) + rr), fill=(c, c + 1, c + 3, 255))

    # 2. Authentic Speedmaster Tachymeter scale on outer ceramic bezel
    f_tachy = ImageFont.truetype(FONT_BOLD, int(_s(11.0)))
    f_tachy_lbl = ImageFont.truetype(FONT_BOLD, int(_s(9.2)))
    tachy_vals = [
        (500, True), (400, True), (350, False), (300, True), (275, False),
        (250, True), (225, False), (200, True), (180, False), (160, True),
        (150, False), (140, True), (130, False), (120, True), (110, True),
        (100, True), (90, True), (85, True), (80, True), (75, True),
        (70, True), (65, True), (60, True),
    ]
    for val, show_num in tachy_vals:
        deg = (3600.0 / val) * 6.0
        rad = math.radians(deg - 90.0)
        ca, sa = math.cos(rad), math.sin(rad)
        dot_r = _s(1.35 if show_num else 1.0)
        dx, dy = _s(CX + 198.5 * ca), _s(CY + 198.5 * sa)
        draw.ellipse((dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r), fill=TACHY_TEXT)
        if show_num:
            tx, ty = _s(CX + 213.5 * ca), _s(CY + 213.5 * sa)
            _draw_centered_text(draw, tx, ty, str(val), f_tachy, TACHY_TEXT)
    _draw_centered_text(draw, _s(CX + 70), _s(CY - 201), "TACHY", f_tachy_lbl, MICRO_TEXT, tracking=_s(0.8))

    # 3. 1/5th-second precision track (r = 179..188)
    for step in range(300):
        deg = step * 1.2
        if step % 25 == 0:
            continue
        if step % 5 == 0:
            _draw_radial_bar(draw, CX, CY, deg, 178.0, 188.0, 1.3, 1.3, SILVER_MID)
        else:
            _draw_radial_bar(draw, CX, CY, deg, 182.5, 188.0, 0.75, 0.75, (86, 90, 98, 255))

    # 4. Applied faceted Rhodium-Silver baton hour indices
    for h in range(12):
        deg = h * 30.0
        if h == 0:
            _draw_radial_bar(draw, CX, CY, -1.5, 158.0, 186.5, 2.2, 3.0, SILVER_HI)
            _draw_radial_bar(draw, CX, CY, 1.5, 158.0, 186.5, 2.2, 3.0, SILVER_HI)
            for d_off in (-4.4, 4.4):
                rad = math.radians(d_off - 90.0)
                dx, dy = _s(CX + 180.5 * math.cos(rad)), _s(CY + 180.5 * math.sin(rad))
                dr = _s(2.1)
                draw.ellipse((dx - dr, dy - dr, dx + dr, dy + dr), fill=LUME_WHITE)
        elif h == 6:
            _draw_radial_bar(draw, CX, CY, deg, 179.0, 187.5, 3.0, 3.4, SILVER_HI)
        elif h in (3, 9):
            _draw_radial_bar(draw, CX, CY, deg, 177.5, 187.5, 2.8, 3.4, SILVER_HI)
            _draw_radial_bar(draw, CX, CY, deg, 179.0, 185.8, 1.1, 1.3, LUME_WHITE)
        else:
            _draw_radial_bar(draw, CX, CY, deg, 158.0, 186.5, 2.4, 4.2, SILVER_MID)
            _draw_radial_bar(draw, CX, CY, deg, 160.5, 184.5, 1.2, 1.8, LUME_WHITE)

    # 5. Upper-dial horological wordmark
    f_title = ImageFont.truetype(FONT_BOLD, int(_s(11.5)))
    f_sub = ImageFont.truetype(FONT_REG, int(_s(8.8)))
    _draw_centered_text(draw, _s(CX), _s(122), "CHRONOMETER", f_title, SILVER_HI, tracking=_s(2.6))
    _draw_centered_text(draw, _s(CX), _s(137), "MOONPHASE", f_sub, MICRO_TEXT, tracking=_s(2.8))

    # 6A. 9 O'clock Coaxial Subdial: Outer 1..31 Pointer Date + Inner 60/20/40 Small Seconds
    sr = _s(SUB_R)
    draw.ellipse(
        (_s(SUB_L_CX) - sr, _s(SUB_L_CY) - sr, _s(SUB_L_CX) + sr, _s(SUB_L_CY) + sr),
        fill=SUB_BG,
        outline=SUB_RING,
        width=max(1, int(_s(1.3))),
    )
    # Recessed inner small-seconds disc (r = 31) with fine guilloché grooves
    r_sec_ring = _s(31.0)
    draw.ellipse(
        (_s(SUB_L_CX) - r_sec_ring, _s(SUB_L_CY) - r_sec_ring, _s(SUB_L_CX) + r_sec_ring, _s(SUB_L_CY) + r_sec_ring),
        outline=(54, 58, 66, 255),
        width=max(1, int(_s(0.9))),
    )
    for gr in range(26, 10, -5):
        gr_s = _s(gr)
        draw.ellipse(
            (_s(SUB_L_CX) - gr_s, _s(SUB_L_CY) - gr_s, _s(SUB_L_CX) + gr_s, _s(SUB_L_CY) + gr_s),
            outline=SUB_GROOVE,
            width=max(1, int(_s(0.7))),
        )

    # Outer 1..31 Pointer Date track (day 31 at 0 deg = 12 o'clock, matching day % 31 -> 0)
    f_date_num = ImageFont.truetype(FONT_BOLD, int(_s(8.4)))
    labeled_days = {31, 5, 10, 15, 20, 25}
    for d_val in range(1, 32):
        deg = (d_val / 31.0) * 360.0
        rad = math.radians(deg - 90.0)
        ca, sa = math.cos(rad), math.sin(rad)
        if d_val in labeled_days:
            _draw_radial_bar(draw, SUB_L_CX, SUB_L_CY, deg, 44.5, 47.8, 1.3, 1.3, SILVER_HI)
            tx = _s(SUB_L_CX + 38.2 * ca)
            ty = _s(SUB_L_CY + 38.2 * sa)
            col = CHRONO_RED if d_val == 31 else SILVER_HI
            _draw_centered_text(draw, tx, ty, str(d_val), f_date_num, col)
        else:
            # Fine radial tick / dot for unlabeled days
            _draw_radial_bar(draw, SUB_L_CX, SUB_L_CY, deg, 44.0, 47.5, 0.85, 0.85, SILVER_LO)

    # Inner Small Seconds track (60 / 20 / 40)
    f_sec_num = ImageFont.truetype(FONT_REG, int(_s(7.2)))
    for k in range(12):
        deg = k * 30.0
        is_major = k in (0, 4, 8)
        _draw_radial_bar(
            draw, SUB_L_CX, SUB_L_CY, deg,
            26.5 if is_major else 28.0, 30.5,
            1.1 if is_major else 0.75, 1.1 if is_major else 0.75,
            SILVER_MID if is_major else SILVER_LO,
        )
    for sec_lbl, deg in (("60", 0.0), ("20", 120.0), ("40", 240.0)):
        rad = math.radians(deg - 90.0)
        _draw_centered_text(
            draw,
            _s(SUB_L_CX + 20.0 * math.cos(rad)),
            _s(SUB_L_CY + 20.0 * math.sin(rad)),
            sec_lbl,
            f_sec_num,
            MICRO_TEXT,
        )

    # 6B. 3 O'clock Subdial: Analog Power / Battery Gauge (0..100%)
    draw.ellipse(
        (_s(SUB_R_CX) - sr, _s(SUB_R_CY) - sr, _s(SUB_R_CX) + sr, _s(SUB_R_CY) + sr),
        fill=SUB_BG,
        outline=SUB_RING,
        width=max(1, int(_s(1.3))),
    )
    for gr in range(36, 10, -5):
        gr_s = _s(gr)
        draw.ellipse(
            (_s(SUB_R_CX) - gr_s, _s(SUB_R_CY) - gr_s, _s(SUB_R_CX) + gr_s, _s(SUB_R_CY) + gr_s),
            outline=SUB_GROOVE,
            width=max(1, int(_s(0.75))),
        )

    # Red low-battery warning arc from 0% to 20% (0 deg to 72 deg clockwise from 12 o'clock)
    r_arc = _s(45.5)
    draw.arc(
        (_s(SUB_R_CX) - r_arc, _s(SUB_R_CY) - r_arc, _s(SUB_R_CX) + r_arc, _s(SUB_R_CY) + r_arc),
        start=-90,
        end=-18,
        fill=CHRONO_RED,
        width=max(1, int(_s(2.4))),
    )

    # 20 precision ticks around 0..100% (every 5%) + numerals 100 / 25 / 50 / 75
    f_pwr_num = ImageFont.truetype(FONT_BOLD, int(_s(9.0)))
    f_pwr_lbl = ImageFont.truetype(FONT_BOLD, int(_s(7.5)))
    for k in range(20):
        pct = k * 5
        deg = pct * 3.6
        is_card = pct % 25 == 0
        is_low = 0 < pct <= 20
        col = CHRONO_RED if is_low else (SILVER_HI if is_card else SILVER_LO)
        _draw_radial_bar(
            draw, SUB_R_CX, SUB_R_CY, deg,
            40.5 if is_card else 43.0, 47.5,
            1.5 if is_card else 0.9, 1.5 if is_card else 0.9,
            col,
        )
    for lbl, deg in (("100", 0.0), ("25", 90.0), ("50", 180.0), ("75", 270.0)):
        rad = math.radians(deg - 90.0)
        r_txt = 31.0 if lbl != "100" else 31.5
        _draw_centered_text(
            draw,
            _s(SUB_R_CX + r_txt * math.cos(rad)),
            _s(SUB_R_CY + r_txt * math.sin(rad)),
            lbl,
            f_pwr_num,
            SILVER_HI,
        )
    _draw_centered_text(draw, _s(SUB_R_CX), _s(SUB_R_CY + 14.5), "POWER", f_pwr_lbl, MICRO_TEXT, tracking=_s(1.2))

    # 7. Signature 6 o'clock Moonphase subdial silver bezel ring (centered at 233, 336)
    mr_out = _s(49.5)
    mr_in = _s(46.5)
    draw.ellipse(
        (_s(MOON_CX) - mr_out, _s(MOON_CY) - mr_out, _s(MOON_CX) + mr_out, _s(MOON_CY) + mr_out),
        fill=SUB_BG,
        outline=SILVER_MID,
        width=max(1, int(_s(1.8))),
    )
    draw.ellipse(
        (_s(MOON_CX) - mr_in, _s(MOON_CY) - mr_in, _s(MOON_CX) + mr_in, _s(MOON_CY) + mr_in),
        outline=(52, 56, 66, 255),
        width=max(1, int(_s(0.9))),
    )

    return img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def render_aod_bg() -> Image.Image:
    """Render pure-black AMOLED AOD background preserving Speedmaster proportions."""
    W = SIZE * SS
    img = Image.new("RGBA", (W, W), BLACK)
    draw = ImageDraw.Draw(img)

    r_bez = _s(192)
    draw.ellipse(
        (_s(CX) - r_bez, _s(CY) - r_bez, _s(CX) + r_bez, _s(CY) + r_bez),
        outline=(30, 32, 38, 255),
        width=max(1, int(_s(1.1))),
    )

    for h in range(12):
        deg = h * 30.0
        if h == 0:
            _draw_radial_bar(draw, CX, CY, -1.5, 160.0, 186.0, 2.0, 2.6, AOD_TICK_MAIN)
            _draw_radial_bar(draw, CX, CY, 1.5, 160.0, 186.0, 2.0, 2.6, AOD_TICK_MAIN)
        elif h == 6:
            _draw_radial_bar(draw, CX, CY, deg, 179.0, 187.0, 2.6, 3.0, AOD_TICK_MAIN)
        elif h in (3, 9):
            _draw_radial_bar(draw, CX, CY, deg, 177.5, 187.0, 2.4, 3.0, AOD_TICK_MAIN)
        else:
            _draw_radial_bar(draw, CX, CY, deg, 162.0, 186.0, 2.0, 3.0, AOD_TICK_SUB)

    mr = _s(48.0)
    draw.ellipse(
        (_s(MOON_CX) - mr, _s(MOON_CY) - mr, _s(MOON_CX) + mr, _s(MOON_CY) + mr),
        outline=(44, 48, 56, 255),
        width=max(1, int(_s(1.1))),
    )

    return img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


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
    w, h = 12, 42
    px, py = 6, 32  # 32 px forward to inner 60/20/40 ring, 10 px tail
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    # Subtle dark shadow halo so it reads clearly over the coaxial date hand
    d.polygon(
        [
            (cx - _s(1.3), _s(py - 29.5)),
            (cx + _s(1.3), _s(py - 29.5)),
            (cx + _s(2.0), _s(py + 8.0)),
            (cx - _s(2.0), _s(py + 8.0)),
        ],
        fill=(0, 0, 0, 175),
    )
    # Tapered polished rhodium-silver subdial needle
    d.polygon(
        [
            (cx - _s(0.6), _s(py - 29.0)),
            (cx + _s(0.6), _s(py - 29.0)),
            (cx + _s(1.4), _s(py + 7.5)),
            (cx - _s(1.4), _s(py + 7.5)),
        ],
        fill=SILVER_HI,
    )
    hr = _s(3.2)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)
    pr = _s(1.2)
    d.ellipse((cx - pr, _s(py) - pr, cx + pr, _s(py) + pr), fill=BLACK)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_battery_hand() -> tuple[Image.Image, int, int]:
    """Render crisp Speedmaster 3h analog Power/Battery gauge hand."""
    w, h = 14, 52
    px, py = 7, 42  # 42 px forward to 0..100% scale, 10 px tail
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    # Pointed rhodium-silver alpha/baton subdial hand
    d.polygon(
        [
            (cx, _s(py - 40.0)),
            (cx + _s(2.2), _s(py - 26.0)),
            (cx + _s(1.7), _s(py + 8.0)),
            (cx - _s(1.7), _s(py + 8.0)),
            (cx - _s(2.2), _s(py - 26.0)),
        ],
        fill=SILVER_HI,
    )
    # Subtle red tip accent matching the Speedmaster chronograph theme
    d.polygon(
        [
            (cx, _s(py - 40.0)),
            (cx + _s(1.3), _s(py - 32.0)),
            (cx - _s(1.3), _s(py - 32.0)),
        ],
        fill=CHRONO_RED,
    )
    hr = _s(3.6)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)
    pr = _s(1.3)
    d.ellipse((cx - pr, _s(py) - pr, cx + pr, _s(py) + pr), fill=BLACK)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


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
    w, h = 20, 232
    px, py = 10, 186
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = _s(px)

    d.polygon(
        [
            (cx - _s(0.85), _s(py - 183)),
            (cx + _s(0.85), _s(py - 183)),
            (cx + _s(1.45), _s(py + 36)),
            (cx - _s(1.45), _s(py + 36)),
        ],
        fill=SILVER_HI,
    )
    d.polygon(
        [
            (cx - _s(0.85), _s(py - 183)),
            (cx + _s(0.85), _s(py - 183)),
            (cx + _s(1.05), _s(py - 148)),
            (cx - _s(1.05), _s(py - 148)),
        ],
        fill=CHRONO_RED,
    )
    cw_r = _s(3.4)
    d.ellipse((cx - cw_r, _s(py + 36) - cw_r, cx + cw_r, _s(py + 36) + cw_r), fill=SILVER_MID)

    hr = _s(6.2)
    d.ellipse((cx - hr, _s(py) - hr, cx + hr, _s(py) + hr), fill=SILVER_HI)
    pr = _s(2.4)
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

    main_bg = render_main_bg()
    aod_bg = render_aod_bg()
    moon_sprites = render_moonphase_sprites()

    date_hand, d_px, d_py = render_pointer_date_hand()
    ssec_hand, ss_px, ss_py = render_small_seconds_hand()
    batt_hand, b_px, b_py = render_battery_hand()

    hour_hand, h_px, h_py = render_baton_hand(
        w=22, h=148, px=11, py=122, length=118, tail=22, half_w=4.6, aod=False
    )
    min_hand, m_px, m_py = render_baton_hand(
        w=18, h=202, px=9, py=172, length=168, tail=26, half_w=3.4, aod=False
    )
    sec_hand, s_px, s_py = render_second_hand()

    aod_hour, ah_px, ah_py = render_baton_hand(
        w=22, h=148, px=11, py=122, length=118, tail=22, half_w=4.4, aod=True, with_hub_cap=False
    )
    aod_min, am_px, am_py = render_baton_hand(
        w=18, h=202, px=9, py=172, length=168, tail=26, half_w=3.2, aod=True, with_hub_cap=True
    )

    placeholder_thumb = Image.new("RGB", (270, 270), (0, 0, 0))

    resources_spec: list[tuple[str, int, Image.Image]] = [
        ("000_main_preview.png", CF_RGB565, placeholder_thumb),
        ("001_main_bg.png", CF_RGB565_A8, main_bg),
    ]

    moon_start = len(resources_spec)
    for i, im in enumerate(moon_sprites):
        resources_spec.append((f"{len(resources_spec):03d}_moon_phase_{i:02d}.png", CF_RGB565_A8, im))

    date_hand_idx = len(resources_spec)
    resources_spec.append((f"{date_hand_idx:03d}_sub_hand_date.png", CF_RGB565_A8, date_hand))
    ssec_hand_idx = len(resources_spec)
    resources_spec.append((f"{ssec_hand_idx:03d}_sub_hand_seconds.png", CF_RGB565_A8, ssec_hand))
    batt_hand_idx = len(resources_spec)
    resources_spec.append((f"{batt_hand_idx:03d}_sub_hand_battery.png", CF_RGB565_A8, batt_hand))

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
        # 9 o'clock Coaxial Hand 1: Pointer Date (0x17, max=31, red crescent tip)
        {
            "tag": TAG_HAND,
            "subs": [
                {
                    "tag": TAG_STRUCT,
                    "x": SUB_L_CX - d_px,
                    "y": SUB_L_CY - d_py,
                    "meta": make_meta(0x17, 31),
                    "refType": 0x61,
                    "images": [date_hand_idx],
                },
                {"tag": TAG_PIVOT, "flag": 1, "pivotX": d_px, "pivotY": d_py},
            ],
        },
        # 9 o'clock Coaxial Hand 2: Small Seconds (0x12, max=60)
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
        # 3 o'clock Analog Battery Hand (0x24, max=100)
        {
            "tag": TAG_HAND,
            "subs": [
                {
                    "tag": TAG_STRUCT,
                    "x": SUB_R_CX - b_px,
                    "y": SUB_R_CY - b_py,
                    "meta": make_meta(0x24, 100),
                    "refType": 0x61,
                    "images": [batt_hand_idx],
                },
                {"tag": TAG_PIVOT, "flag": 1, "pivotX": b_px, "pivotY": b_py},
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
                *moon_layers,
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
