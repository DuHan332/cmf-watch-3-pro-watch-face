#!/usr/bin/env python3
"""Generate the Japanese Zen (Karesansui / Washi Sand) watch face for CMF Watch 3 Pro.

Style (Washi Sand Edition):
  - Warm Kyoto Washi / raked white-sand dial (#EAE4D9) with subtle paper grain
  - Authentic Karesansui (枯山水) concentric sand ripples radiating from a sculpted
    twin-stone basalt rock formation with subtle moss (苔) accent and soft shadow
  - Classic twin-bar 12 o'clock orientation index + vermilion lacquer dot
  - 3 o'clock traditional Vermilion Hanko Seal (日/月/火/水/木/金/土) paired with
    traditional vertical side inscription (边款: 周日..周六) + Mincho serif date
  - Faceted obsidian-black Dauphine hands + fine sweep second hand with floating
    vermilion moon dot
  - Serene dark AMOLED AOD with subtle Karesansui ripples, calm matte silver
    dauphine hands (no harsh specular split), and mandatory 270x270 thumbnail
"""

from __future__ import annotations

import json
import math
import random
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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

SIZE = 466
CX = CY = SIZE // 2  # 233
SS = 4  # 4x supersampling

FONT_SERIF = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"
FONT_SERIF_BOLD = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"

# Washi Sand palette
WASHI_OUTER = (229, 223, 212, 255)
WASHI_INNER = (237, 232, 222, 255)
RING_COL = (196, 189, 176, 255)
RIPPLE_RGB = (182, 175, 162)
TICK_MAIN = (42, 39, 36, 255)
TICK_SUB = (126, 120, 111, 255)
INK_DARK = (32, 30, 28, 255)
INK_MUTED = (96, 91, 84, 255)
HAND_HI = (60, 57, 54, 255)
HAND_LO = (20, 19, 18, 255)
SEC_STEM = (78, 74, 68, 235)
VERMILION = (196, 48, 38, 255)
HANKO_BG = (182, 42, 33, 255)
HANKO_INNER = (232, 112, 98, 175)
HANKO_TEXT = (246, 242, 234, 255)
DIVIDER_COL = (172, 165, 152, 255)

# Rock & moss palette (natural Kyoto basalt + subtle moss)
ROCK_SHADOW = (158, 151, 139, 115)
ROCK_BASE = (64, 62, 58, 255)
ROCK_DARK = (44, 42, 40, 255)
ROCK_LIGHT = (92, 89, 82, 255)
ROCK_EDGE = (118, 113, 104, 255)
MOSS_DARK = (76, 92, 64, 220)
MOSS_LIGHT = (102, 118, 84, 210)

# AOD palette (pure black AMOLED + serene faint Karesansui + calm matte hands)
BLACK = (0, 0, 0, 255)
AOD_RIPPLE_RGB = (58, 56, 60)
AOD_RING = (38, 37, 42, 255)
AOD_ROCK_FILL = (20, 20, 23, 255)
AOD_ROCK_STROKE = (68, 66, 72, 255)
AOD_TICK_MAIN = (108, 105, 100, 255)
AOD_TICK_SUB = (64, 62, 59, 255)
AOD_HAND_MATTE = (154, 150, 143, 255)
AOD_HAND_EDGE = (134, 130, 124, 255)
AOD_VERMILION = (152, 44, 36, 255)

# Rock formation focal center (lower-left golden-ratio balance)
STONE_CX = 142.0
STONE_CY = 304.0


def _s(v: float) -> float:
    return v * SS


def _draw_tick(
    draw: ImageDraw.ImageDraw,
    deg: float,
    r0: float,
    r1: float,
    width: float,
    color: tuple[int, int, int, int],
) -> None:
    rad = math.radians(deg - 90.0)
    ca, sa = math.cos(rad), math.sin(rad)
    px, py = -sa, ca
    hw = _s(width) / 2.0
    x1, y1 = _s(CX + r0 * ca), _s(CY + r0 * sa)
    x2, y2 = _s(CX + r1 * ca), _s(CY + r1 * sa)
    draw.polygon(
        [
            (x1 - px * hw, y1 - py * hw),
            (x1 + px * hw, y1 + py * hw),
            (x2 + px * hw, y2 + py * hw),
            (x2 - px * hw, y2 - py * hw),
        ],
        fill=color,
    )


def _draw_karesansui_stones(layer: Image.Image, *, aod: bool = False) -> None:
    """Draw a sculpted twin-stone Kyoto Karesansui rock group (主石 + 添石)."""
    draw = ImageDraw.Draw(layer)
    cx, cy = STONE_CX, STONE_CY

    # Main sculpted basalt stone (organic faceted silhouette)
    main_poly = [
        (_s(cx - 21), _s(cy + 4)),
        (_s(cx - 17), _s(cy - 9)),
        (_s(cx - 5), _s(cy - 15)),
        (_s(cx + 8), _s(cy - 12)),
        (_s(cx + 18), _s(cy - 3)),
        (_s(cx + 16), _s(cy + 8)),
        (_s(cx + 3), _s(cy + 12)),
        (_s(cx - 13), _s(cy + 11)),
    ]
    # Companion smaller stone (添石) nestled to lower-right
    sub_poly = [
        (_s(cx + 15), _s(cy + 10)),
        (_s(cx + 21), _s(cy + 4)),
        (_s(cx + 30), _s(cy + 6)),
        (_s(cx + 32), _s(cy + 13)),
        (_s(cx + 25), _s(cy + 16)),
        (_s(cx + 17), _s(cy + 15)),
    ]

    if aod:
        # Serene low-OPR silhouette for AMOLED AOD
        draw.polygon(main_poly, fill=AOD_ROCK_FILL, outline=AOD_ROCK_STROKE)
        draw.polygon(sub_poly, fill=AOD_ROCK_FILL, outline=AOD_ROCK_STROKE)
        # Subtle ridge line
        draw.line(
            [(_s(cx - 14), _s(cy - 2)), (_s(cx - 3), _s(cy - 7)), (_s(cx + 12), _s(cy - 2))],
            fill=(40, 39, 44, 255),
            width=max(1, int(_s(0.9))),
        )
        return

    # Clean flat Sumi-ink / Japanese woodblock silhouette (no 3D facets or cast shadow)
    draw.polygon(main_poly, fill=ROCK_BASE)
    # Subtle flat Kyoto moss (苔) accent on the upper-left shoulder
    moss_main = [
        (_s(cx - 16), _s(cy + 1)),
        (_s(cx - 12), _s(cy - 5)),
        (_s(cx - 4), _s(cy - 3)),
        (_s(cx - 6), _s(cy + 3)),
        (_s(cx - 14), _s(cy + 5)),
    ]
    draw.polygon(moss_main, fill=MOSS_DARK)

    # Flat companion stone (添石) in slightly deeper ink tone
    draw.polygon(sub_poly, fill=ROCK_DARK)


def _add_subtle_washi_grain(img: Image.Image) -> None:
    """Apply ultra-subtle deterministic paper warmth variation on 466x466 Washi dial."""
    rng = random.Random(2026)
    px = img.load()
    w, h = img.size
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b, a = px[x, y]
            # Only tint light washi background pixels
            if r > 205 and g > 200 and b > 185:
                d = rng.randint(-3, 3)
                px[x, y] = (
                    max(0, min(255, r + d)),
                    max(0, min(255, g + d)),
                    max(0, min(255, b + d)),
                    a,
                )


def render_main_bg() -> Image.Image:
    """Render 466x466 Washi Sand Karesansui main dial."""
    W = SIZE * SS
    img = Image.new("RGBA", (W, W), WASHI_OUTER)
    draw = ImageDraw.Draw(img)

    # Recessed inner sand court
    r_disc = _s(201)
    draw.ellipse((_s(CX) - r_disc, _s(CY) - r_disc, _s(CX) + r_disc, _s(CY) + r_disc), fill=WASHI_INNER)

    # Karesansui concentric sand ripples radiating from the sculpted stone group
    ripple_layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ripple_layer)
    fx, fy = _s(STONE_CX + 3), _s(STONE_CY + 1)

    radii = list(range(34, 330, 13))
    for idx, rr in enumerate(radii):
        fade = max(0.20, 1.0 - idx / (len(radii) * 1.12))
        alpha = int(175 * fade)
        r_px = _s(rr)
        rd.ellipse(
            (fx - r_px, fy - r_px, fx + r_px, fy + r_px),
            outline=(RIPPLE_RGB[0], RIPPLE_RGB[1], RIPPLE_RGB[2], alpha),
            width=max(1, int(_s(1.15))),
        )

    _draw_karesansui_stones(ripple_layer, aod=False)

    clip_mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(clip_mask).ellipse((_s(CX - 200), _s(CY - 200), _s(CX + 200), _s(CY + 200)), fill=255)
    clipped = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    clipped.paste(ripple_layer, (0, 0), clip_mask)
    img.alpha_composite(clipped)
    draw = ImageDraw.Draw(img)

    # Outer hairline ring framing the sand garden
    r_ring = _s(201)
    draw.ellipse(
        (_s(CX) - r_ring, _s(CY) - r_ring, _s(CX) + r_ring, _s(CY) + r_ring),
        outline=RING_COL,
        width=max(1, int(_s(1.0))),
    )

    # 12 minimalist hour indices (twin batons at 12 for classic dress-watch orientation)
    for h in range(12):
        deg = h * 30.0
        if h == 0:
            _draw_tick(draw, -1.0, 207, 223, 1.6, TICK_MAIN)
            _draw_tick(draw, 1.0, 207, 223, 1.6, TICK_MAIN)
            vr = _s(4.0)
            vy = _s(CY - 190)
            draw.ellipse((_s(CX) - vr, vy - vr, _s(CX) + vr, vy + vr), fill=VERMILION)
        elif h in (3, 6, 9):
            _draw_tick(draw, deg, 207, 223, 2.0, TICK_MAIN)
        else:
            _draw_tick(draw, deg, 211, 223, 1.5, TICK_SUB)

    # Subtle horizontal hairline separating the 3 o'clock Hanko+Side-Note from Mincho Date
    draw.line((_s(334), _s(243), _s(378), _s(243)), fill=DIVIDER_COL, width=max(1, int(_s(0.95))))

    out = img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    _add_subtle_washi_grain(out)
    return out


def render_aod_bg() -> Image.Image:
    """Render serene low-OPR AMOLED AOD with faint Karesansui ripples and stone silhouette."""
    W = SIZE * SS
    img = Image.new("RGBA", (W, W), BLACK)

    # Faint Karesansui concentric ripples in dark ash (keeps AMOLED power very low)
    ripple_layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ripple_layer)
    fx, fy = _s(STONE_CX + 3), _s(STONE_CY + 1)

    radii = list(range(34, 290, 15))
    for idx, rr in enumerate(radii):
        fade = max(0.16, 1.0 - idx / (len(radii) * 1.05))
        alpha = int(145 * fade)
        r_px = _s(rr)
        rd.ellipse(
            (fx - r_px, fy - r_px, fx + r_px, fy + r_px),
            outline=(AOD_RIPPLE_RGB[0], AOD_RIPPLE_RGB[1], AOD_RIPPLE_RGB[2], alpha),
            width=max(1, int(_s(1.0))),
        )

    _draw_karesansui_stones(ripple_layer, aod=True)

    clip_mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(clip_mask).ellipse((_s(CX - 200), _s(CY - 200), _s(CX + 200), _s(CY + 200)), fill=255)
    clipped = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    clipped.paste(ripple_layer, (0, 0), clip_mask)
    img.alpha_composite(clipped)
    draw = ImageDraw.Draw(img)

    # Faint framing hairline
    r_ring = _s(201)
    draw.ellipse(
        (_s(CX) - r_ring, _s(CY) - r_ring, _s(CX) + r_ring, _s(CY) + r_ring),
        outline=AOD_RING,
        width=max(1, int(_s(0.9))),
    )

    for h in range(12):
        deg = h * 30.0
        if h == 0:
            _draw_tick(draw, -1.0, 207, 223, 1.5, AOD_TICK_MAIN)
            _draw_tick(draw, 1.0, 207, 223, 1.5, AOD_TICK_MAIN)
            vr = _s(3.4)
            vy = _s(CY - 190)
            draw.ellipse((_s(CX) - vr, vy - vr, _s(CX) + vr, vy + vr), fill=AOD_VERMILION)
        elif h in (3, 6, 9):
            _draw_tick(draw, deg, 207, 223, 1.9, AOD_TICK_MAIN)
        else:
            _draw_tick(draw, deg, 211, 223, 1.4, AOD_TICK_SUB)

    return img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def render_dauphine_hand(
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
    """Render vertical (12 o'clock) Dauphine blade hand.

    Main mode uses faceted obsidian light/dark halves; AOD mode uses a calm,
    uniform matte warm-silver silhouette without harsh highlight split.
    """
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def pt(along: float, perp: float) -> tuple[float, float]:
        # Vertical 12 o'clock: along goes UP (-y), perp goes RIGHT (+x)
        return (_s(px + perp), _s(py - along))

    tip = pt(length, 0)
    tail_pt = pt(-tail, 0)
    mid_r = pt(8, half_w)
    mid_l = pt(8, -half_w)
    tail_r = pt(-tail * 0.65, half_w * 0.45)
    tail_l = pt(-tail * 0.65, -half_w * 0.45)
    full_poly = [tip, mid_r, tail_r, tail_pt, tail_l, mid_l]

    if aod:
        # Calm matte uniform silver blade (subtle dark edge halo for overlap separation)
        d.polygon(
            [
                pt(length + 1.2, 0),
                pt(8, half_w + 1.2),
                pt(-tail * 0.65, half_w * 0.45 + 1.0),
                pt(-tail - 1.2, 0),
                pt(-tail * 0.65, -half_w * 0.45 - 1.0),
                pt(8, -half_w - 1.2),
            ],
            fill=(0, 0, 0, 185),
        )
        d.polygon(full_poly, fill=AOD_HAND_MATTE, outline=AOD_HAND_EDGE)
        if with_hub_cap:
            cr = _s(5.4)
            d.ellipse((_s(px) - cr, _s(py) - cr, _s(px) + cr, _s(py) + cr), fill=AOD_VERMILION)
            ir = _s(2.0)
            d.ellipse((_s(px) - ir, _s(py) - ir, _s(px) + ir, _s(py) + ir), fill=BLACK)
    else:
        # Soft drop shadow on Washi paper
        d.polygon(
            [
                pt(length + 1.6, 1.2),
                pt(8, half_w + 1.8),
                pt(-tail * 0.65, half_w * 0.45 + 1.4),
                pt(-tail - 1.4, 1.0),
                pt(-tail * 0.65, -half_w * 0.45 - 0.8),
                pt(8, -half_w - 1.0),
            ],
            fill=(0, 0, 0, 42),
        )
        d.polygon([tip, mid_r, tail_r, tail_pt], fill=HAND_HI)
        d.polygon([tip, tail_pt, tail_l, mid_l], fill=HAND_LO)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_second_hand() -> tuple[Image.Image, int, int]:
    """Render fine needle second hand with floating Vermilion Moon dot + hub cap."""
    w, h = 20, 234
    px, py = 10, 194  # 194 px forward, 40 px counterweight tail
    img = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    cx = _s(px)
    # Tapered dark ink needle
    d.polygon(
        [
            (cx - _s(0.7), _s(py - 188)),
            (cx + _s(0.7), _s(py - 188)),
            (cx + _s(1.1), _s(py + 34)),
            (cx - _s(1.1), _s(py + 34)),
        ],
        fill=SEC_STEM,
    )
    # Floating Vermilion Red moon dot at r=172
    mr = _s(5.2)
    my = _s(py - 172)
    d.ellipse((cx - mr, my - mr, cx + mr, my + mr), fill=VERMILION)

    # Hub cap
    cr = _s(5.6)
    d.ellipse((cx - cr, _s(py) - cr, cx + cr, _s(py) + cr), fill=HAND_LO)
    ir = _s(2.6)
    d.ellipse((cx - ir, _s(py) - ir, cx + ir, _s(py) + ir), fill=VERMILION)

    return img.resize((w, h), Image.Resampling.LANCZOS), px, py


def render_weekday_sprites() -> list[Image.Image]:
    """Render 7 weekday sprites (0=SUN..6=SAT) combining:
      - Traditional Vermilion Hanko Seal (日 月 火 水 木 金 土)
      - Traditional vertical Chinese side-inscription / 边款 (周日..周六)
    Sized 62x40 so both sit harmoniously above the hairline at 3 o'clock.
    """
    w, h = 62, 40
    # 0=Sun..6=Sat
    elements = ["日", "月", "火", "水", "木", "金", "土"]
    cn_days = ["日", "一", "二", "三", "四", "五", "六"]

    f_seal = ImageFont.truetype(FONT_SERIF_BOLD, int(_s(20.5)))
    f_note = ImageFont.truetype(FONT_SERIF, int(_s(12.2)))

    out: list[Image.Image] = []
    for elem, cn in zip(elements, cn_days):
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)

        # Left: Vermilion Hanko Seal (35x35 centered at x=20, y=20)
        scx, scy = _s(20.5), _s(20.0)
        sh = _s(17.5)
        d.rounded_rectangle(
            (scx - sh, scy - sh, scx + sh, scy + sh),
            radius=_s(3.8),
            fill=HANKO_BG,
            outline=VERMILION,
            width=max(1, int(_s(1.1))),
        )
        sh_in = _s(14.5)
        d.rounded_rectangle(
            (scx - sh_in, scy - sh_in, scx + sh_in, scy + sh_in),
            radius=_s(2.2),
            outline=HANKO_INNER,
            width=max(1, int(_s(0.8))),
        )
        bbox = d.textbbox((0, 0), elem, font=f_seal)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.text((scx - tw / 2.0 - bbox[0], scy - th / 2.0 - bbox[1]), elem, font=f_seal, fill=HANKO_TEXT)

        # Right: Traditional vertical side inscription (边款): "周" over "四" (x=49)
        nx = _s(49.5)
        note_col = VERMILION if cn == "日" else INK_MUTED
        for ch, ny in (("周", _s(12.0)), (cn, _s(27.5))):
            b = d.textbbox((0, 0), ch, font=f_note)
            cw, ch_h = b[2] - b[0], b[3] - b[1]
            d.text((nx - cw / 2.0 - b[0], ny - ch_h / 2.0 - b[1]), ch, font=f_note, fill=note_col)

        out.append(im.resize((w, h), Image.Resampling.LANCZOS))
    return out


def render_day_digit_sprites() -> list[Image.Image]:
    """Render 10 Mincho serif day digits (0..9) sized 13x24."""
    w, h = 13, 24
    font = ImageFont.truetype(FONT_SERIF, int(_s(20.5)))
    out: list[Image.Image] = []
    for d_val in range(10):
        im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        s_val = str(d_val)
        b = d.textbbox((0, 0), s_val, font=font)
        tw, th = b[2] - b[0], b[3] - b[1]
        d.text((_s(w / 2.0) - tw / 2.0 - b[0], _s(h / 2.0) - th / 2.0 - b[1]), s_val, font=font, fill=INK_DARK)
        out.append(im.resize((w, h), Image.Resampling.LANCZOS))
    return out


def build_zen_project() -> Path:
    out_dir = REPO_ROOT / "watchfaces" / "Zen"
    assets_dir = out_dir / "assets"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)

    main_bg = render_main_bg()
    aod_bg = render_aod_bg()
    weekdays = render_weekday_sprites()
    day_digits = render_day_digit_sprites()

    hour_hand, h_px, h_py = render_dauphine_hand(
        w=22, h=156, px=11, py=130, length=126, tail=22, half_w=5.2, aod=False
    )
    min_hand, m_px, m_py = render_dauphine_hand(
        w=18, h=216, px=9, py=186, length=182, tail=26, half_w=3.8, aod=False
    )
    sec_hand, s_px, s_py = render_second_hand()

    aod_hour, ah_px, ah_py = render_dauphine_hand(
        w=22, h=156, px=11, py=130, length=126, tail=22, half_w=4.9, aod=True, with_hub_cap=False
    )
    aod_min, am_px, am_py = render_dauphine_hand(
        w=18, h=216, px=9, py=186, length=182, tail=26, half_w=3.6, aod=True, with_hub_cap=True
    )

    placeholder_thumb = Image.new("RGB", (270, 270), (0, 0, 0))

    resources_spec: list[tuple[str, int, Image.Image]] = [
        ("000_main_preview.png", CF_RGB565, placeholder_thumb),
        ("001_main_bg.png", CF_RGB565_A8, main_bg),
    ]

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
    enc = b"Zen"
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
                {"tag": TAG_NAME, "text": "Zen"},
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
                # 3 o'clock Hanko Seal (木) + vertical side inscription (周四): x=326..388, y=197..237
                {
                    "tag": TAG_NUMBER,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 326,
                            "y": 197,
                            "meta": make_meta(0x18, 100000),
                            "refType": 0x61,
                            "images": list(range(weekday_start, weekday_start + 7)),
                        },
                        {"tag": TAG_FMT, "hex": "81"},
                    ],
                },
                # 3 o'clock Mincho Serif Day (08) centered under hairline: x=343..369, y=248..272
                {
                    "tag": TAG_NUMBER,
                    "subs": [
                        {
                            "tag": TAG_STRUCT,
                            "x": 343,
                            "y": 248,
                            "meta": make_meta(0x17, 100000),
                            "refType": 0x61,
                            "images": list(range(day_start, day_start + 10)),
                        },
                        {"tag": TAG_FMT, "hex": "82"},
                    ],
                },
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
        "name": "Zen",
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

    out_bin = out_dir / "Zen.bin"
    binary = pack_from_dir(out_dir, out_bin, auto_preview=False, validate=True, device="watch_3_pro")
    report = validate_bin(binary, device="watch_3_pro")
    assert report.ok, f"Validation failed: {report.errors}"

    print(f"Built {out_dir}")
    print(f"Packed {out_bin} ({len(binary):,} bytes, {report.resource_count} resources)")
    for sb in report.screen_budgets:
        print(f"  RAM ({sb.screen_name}): {sb.decoded_bytes / 1e6:.2f} MB / 5.0 MB")
    return out_bin


if __name__ == "__main__":
    build_zen_project()
