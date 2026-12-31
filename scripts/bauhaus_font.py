"""Pure geometric Bauhaus / Max Bill / NOMOS-inspired vector numeral renderer.

Constructs digits 0-9 strictly from mathematical circles, circular arcs, and
uniform-width straight lines with crisp flat geometric terminals (rendered via
exact normal-offset stroke polygons at high supersampling).
"""

from __future__ import annotations

import math
from typing import Iterable

from PIL import Image, ImageDraw

Point = tuple[float, float]


def _arc_points(cx: float, cy: float, r: float, a0_deg: float, a1_deg: float, steps: int = 48) -> list[Point]:
    """Sample a circular arc in screen coords (0 deg = right, 90 deg = down)."""
    pts: list[Point] = []
    for i in range(steps + 1):
        a = math.radians(a0_deg + (a1_deg - a0_deg) * (i / steps))
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _draw_stroke(
    draw: ImageDraw.ImageDraw,
    pts: list[Point],
    width: float,
    fill: tuple[int, int, int, int],
    *,
    closed: bool = False,
    round_caps: bool = False,
) -> None:
    """Render a mathematically uniform-width stroke along a polyline/arc."""
    if len(pts) < 2:
        return
    # Deduplicate consecutive identical points
    clean: list[Point] = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-4:
            clean.append(p)
    if len(clean) < 2:
        return

    hw = width / 2.0
    n = len(clean)

    def unit_normal(a: Point, b: Point) -> Point:
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        if ln < 1e-9:
            return (0.0, 0.0)
        return (-dy / ln, dx / ln)

    left: list[Point] = []
    right: list[Point] = []

    for i in range(n):
        if closed:
            p_prev = clean[(i - 1) % n]
            p_curr = clean[i]
            p_next = clean[(i + 1) % n]
            n1 = unit_normal(p_prev, p_curr)
            n2 = unit_normal(p_curr, p_next)
            bx, by = n1[0] + n2[0], n1[1] + n2[1]
            bl = math.hypot(bx, by)
            if bl < 1e-6:
                nx, ny = n1
                scale = hw
            else:
                nx, ny = bx / bl, by / bl
                dot = max(0.35, nx * n1[0] + ny * n1[1])
                scale = min(hw / dot, hw * 2.2)
            left.append((p_curr[0] + nx * scale, p_curr[1] + ny * scale))
            right.append((p_curr[0] - nx * scale, p_curr[1] - ny * scale))
        else:
            p_curr = clean[i]
            if i == 0:
                nx, ny = unit_normal(clean[0], clean[1])
                scale = hw
            elif i == n - 1:
                nx, ny = unit_normal(clean[-2], clean[-1])
                scale = hw
            else:
                n1 = unit_normal(clean[i - 1], p_curr)
                n2 = unit_normal(p_curr, clean[i + 1])
                bx, by = n1[0] + n2[0], n1[1] + n2[1]
                bl = math.hypot(bx, by)
                if bl < 1e-6:
                    nx, ny = n1
                    scale = hw
                else:
                    nx, ny = bx / bl, by / bl
                    dot = max(0.35, nx * n1[0] + ny * n1[1])
                    scale = min(hw / dot, hw * 2.1)
            left.append((p_curr[0] + nx * scale, p_curr[1] + ny * scale))
            right.append((p_curr[0] - nx * scale, p_curr[1] - ny * scale))

    if closed:
        # Draw each quad segment around the closed loop to avoid self-intersection issues
        for i in range(n):
            j = (i + 1) % n
            draw.polygon([left[i], left[j], right[j], right[i]], fill=fill)
    else:
        for i in range(n - 1):
            draw.polygon([left[i], left[i + 1], right[i + 1], right[i]], fill=fill)
        if round_caps:
            for ep in (clean[0], clean[-1]):
                draw.ellipse((ep[0] - hw, ep[1] - hw, ep[0] + hw, ep[1] + hw), fill=fill)


def _draw_circle_ring(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    width: float,
    fill: tuple[int, int, int, int],
) -> None:
    pts = _arc_points(cx, cy, r, 0.0, 360.0, steps=72)[:-1]
    _draw_stroke(draw, pts, width, fill, closed=True)


def draw_bauhaus_digit(
    draw: ImageDraw.ImageDraw,
    digit: str,
    center_x: float,
    center_y: float,
    cap_h: float,
    fill: tuple[int, int, int, int],
    *,
    stroke_ratio: float = 0.115,
) -> None:
    """Draw a single Bauhaus geometric numeral centered at (center_x, center_y).

    Normalized glyph box: width = 0.62 * cap_h, height = cap_h (stroke centerline
    sits inset by sw/2 so visual bounds align crisply to cap_h).
    """
    sw = cap_h * stroke_ratio
    h = cap_h - sw
    w = cap_h * 0.62 - sw
    x0 = center_x - w / 2.0
    x1 = center_x + w / 2.0
    y0 = center_y - h / 2.0
    y1 = center_y + h / 2.0
    xm = center_x
    ym = center_y

    if digit == "0":
        # Pure Bauhaus stadium/geometric O (circular top & bottom semicircles + vertical sides)
        r = w / 2.0
        top = _arc_points(xm, y0 + r, r, 180.0, 360.0, steps=36)
        bot = _arc_points(xm, y1 - r, r, 0.0, 180.0, steps=36)
        _draw_stroke(draw, top + bot, sw, fill, closed=True)

    elif digit == "1":
        # Iconic Max Bill / Bauhaus 1: crisp vertical stem + sharp geometric diagonal flag
        sx = xm + w * 0.09
        # Vertical stem extending full height
        _draw_stroke(draw, [(sx, y0), (sx, y1 + sw * 0.5)], sw, fill)
        # Clean diagonal flag meeting top of stem seamlessly
        flag_start = (sx - w * 0.44, y0 + h * 0.23)
        flag_end = (sx + sw * 0.15, y0 + sw * 0.05)
        _draw_stroke(draw, [flag_start, (sx, y0 + sw * 0.05)], sw, fill)
        # Crisp flat top cap trim at stem apex
        draw.rectangle((sx - sw / 2.0, y0 - sw / 2.0, sx + sw / 2.0, y0 + sw * 0.35), fill=fill)

    elif digit == "2":
        # Iconic Bauhaus / Max Bill 2: pure circular upper arc -> crisp diagonal -> flat base
        r = w / 2.0
        cy_top = y0 + r
        # Arc from 188 deg clockwise over top to 402 deg (42 deg) so tangent aligns into diagonal
        arc = _arc_points(xm, cy_top, r, 188.0, 402.0, steps=48)
        # Straight diagonal from arc tangent to bottom-left corner, then horizontal base
        path = arc + [(x0 + sw * 0.12, y1), (x1 + sw * 0.48, y1)]
        _draw_stroke(draw, path, sw, fill)

    elif digit == "3":
        # Iconic Bauhaus flat-top 3: horizontal top bar -> crisp diagonal -> circular lower bowl
        r_bot = w * 0.52
        cy_bot = y1 - r_bot
        cx_bot = xm - w * 0.02
        # Top bar + diagonal to bowl neck
        top_part = [(x0 + w * 0.02, y0), (x1 - w * 0.04, y0), (xm - w * 0.04, cy_bot - r_bot)]
        # Smooth circular lower bowl (~265 deg from -90 deg clockwise to 168 deg)
        bowl = _arc_points(cx_bot, cy_bot, r_bot, -90.0, 166.0, steps=52)
        _draw_stroke(draw, top_part + bowl[1:], sw, fill)

    elif digit == "4":
        # Iconic Bauhaus geometric 4: sharp diagonal + horizontal bar + clean vertical stem
        stem_x = x1 - w * 0.24
        bar_y = y0 + h * 0.68
        # Sharp triangular diagonal from top apex to left crossbar corner, then across
        _draw_stroke(draw, [(stem_x, y0), (x0, bar_y), (x1 + sw * 0.42, bar_y)], sw, fill)
        # Full vertical stem
        _draw_stroke(draw, [(stem_x, y0), (stem_x, y1 + sw * 0.5)], sw, fill)

    elif digit == "5":
        # Classic Bauhaus 5: horizontal top bar -> vertical drop -> true circular lower bowl
        r_bot = w * 0.52
        cy_bot = y1 - r_bot
        cx_bot = xm - w * 0.02
        bowl = _arc_points(cx_bot, cy_bot, r_bot, -142.0, 164.0, steps=52)
        drop_x = bowl[0][0]
        top_drop = [(x1 - w * 0.04, y0), (drop_x, y0), bowl[0]]
        _draw_stroke(draw, top_drop + bowl[1:], sw, fill)

    elif digit == "6":
        # Classic Max Bill / Bauhaus 6: crisp straight diagonal stem tangent to perfect bottom circle
        r = w * 0.50
        cy_b = y1 - r
        _draw_circle_ring(draw, xm, cy_b, r, sw, fill)
        # Tangent point on upper-left of circle (around 212 deg) up to upper-right top
        ang = math.radians(212.0)
        tx = xm + r * math.cos(ang)
        ty = cy_b + r * math.sin(ang)
        # Extend along the circle tangent line up to y0
        # Tangent direction clockwise at 212 deg is (-sin(212), cos(212)) = (0.530, -0.848)
        dx, dy = -math.sin(ang), math.cos(ang)
        t = (y0 - ty) / dy
        top_pt = (tx + dx * t, y0)
        _draw_stroke(draw, [top_pt, (tx, ty)], sw, fill)

    elif digit == "7":
        # Pure Bauhaus 7: crisp horizontal top bar + straight geometric diagonal
        _draw_stroke(draw, [(x0 - sw * 0.25, y0), (x1, y0), (x0 + w * 0.22, y1 + sw * 0.45)], sw, fill)

    elif digit == "8":
        # Iconic Bauhaus 8: two stacked true geometric circles (optical 0.86 upper/lower ratio)
        r_bot = h * 0.275
        r_top = h * 0.225
        cy_bot = y1 - r_bot
        cy_top = y0 + r_top
        _draw_circle_ring(draw, xm, cy_top, r_top, sw, fill)
        _draw_circle_ring(draw, xm, cy_bot, r_bot, sw, fill)

    elif digit == "9":
        # Exact 180-deg Bauhaus geometric twin of 6: perfect top circle + tangent diagonal stem
        r = w * 0.50
        cy_t = y0 + r
        _draw_circle_ring(draw, xm, cy_t, r, sw, fill)
        ang = math.radians(32.0)
        tx = xm + r * math.cos(ang)
        ty = cy_t + r * math.sin(ang)
        dx, dy = -math.sin(ang), math.cos(ang)  # (-0.530, +0.848)
        t = (y1 - ty) / dy
        bot_pt = (tx + dx * t, y1)
        _draw_stroke(draw, [(tx, ty), bot_pt], sw, fill)


def draw_bauhaus_number(
    draw: ImageDraw.ImageDraw,
    text: str,
    center_x: float,
    center_y: float,
    cap_h: float,
    fill: tuple[int, int, int, int],
    *,
    stroke_ratio: float = 0.115,
    spacing_ratio: float = 0.14,
) -> None:
    """Draw a multi-digit Bauhaus numeral string (e.g. '10') centered at (center_x, center_y)."""
    glyph_w = cap_h * 0.62
    gap = cap_h * spacing_ratio
    total_w = len(text) * glyph_w + max(0, len(text) - 1) * gap
    x = center_x - total_w / 2.0 + glyph_w / 2.0
    for ch in text:
        draw_bauhaus_digit(draw, ch, x, center_y, cap_h, fill, stroke_ratio=stroke_ratio)
        x += glyph_w + gap
