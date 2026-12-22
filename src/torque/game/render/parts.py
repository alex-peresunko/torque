"""Painters for single vehicle parts.

They work in screen pixels and are shared by the Run scene, the Build scene and the toolbar
icons, so a part looks the same everywhere.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable

import pygame

from torque.game.render import prims
from torque.game.render.canvas import AnyColor, Canvas
from torque.game.ui import theme

Point = tuple[float, float]
Squash = tuple[Point, float]
"""Screen direction toward the ground contact and how far a tyre gives there, px."""


def part_zoom(radius_px: float, reference: float) -> float:
    return max(0.5, min(2.5, radius_px / reference))


def _bowed(a: Point, b: Point, bow: float, pieces: int) -> list[Point]:
    """Points along a half sine wave from ``a`` to ``b``, ``bow`` pixels off in the middle."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = dy / length, -dx / length
    out: list[Point] = []
    for i in range(pieces + 1):
        t = i / pieces
        off = bow * math.sin(math.pi * t)
        out.append((a[0] + dx * t + nx * off, a[1] + dy * t + ny * off))
    return out


def paint_beam(
    canvas: Canvas,
    a: Point,
    b: Point,
    width: float,
    fill: theme.Color = theme.BEAM,
    *,
    broken: bool = False,
    bow: float = 0.0,
) -> None:
    """A girder; ``bow`` bends its middle sideways by that many pixels (a squeezed long beam),
    and a broken one with a bow is folded there."""
    if broken:
        thin = max(2.0, width * 0.6)
        fold = _bowed(a, b, bow, 2) if bow else [a, b]
        for p, q in itertools.pairwise(fold):
            canvas.line(p, q, thin, theme.BEAM_BROKEN)
        return
    points = _bowed(a, b, bow, 10) if abs(bow) >= 1.0 else [a, b]
    pieces = list(itertools.pairwise(points))
    for p, q in pieces:
        canvas.line(p, q, width, theme.BEAM_EDGE)
    inner = width - max(2.0, width * 0.3)
    for p, q in pieces:
        canvas.line(p, q, inner, fill)
    if inner >= 4:
        for p, q in pieces:
            _shine(canvas, p, q, inner, fill)
    if len(pieces) == 1:  # on a bent beam the overlapping ends would show as rings
        canvas.shade_tube(a, b, width, gloss=0.8, strength=0.75)


def _shine(canvas: Canvas, a: Point, b: Point, inner: float, fill: theme.Color) -> None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    # shine on the upper side of the girder
    nx, ny = -dy / length, dx / length
    if ny > 0:
        nx, ny = -nx, -ny
    off = inner * 0.3
    canvas.line(
        (a[0] - nx * off, a[1] - ny * off),
        (b[0] - nx * off, b[1] - ny * off),
        max(1.0, inner * 0.3),
        theme.shade(fill, 0.84),
        round_caps=False,
    )
    off = inner * 0.2
    canvas.line(
        (a[0] + nx * off, a[1] + ny * off),
        (b[0] + nx * off, b[1] + ny * off),
        max(1.0, inner * 0.2),
        theme.lerp_color(fill, theme.BEAM_SHINE, 0.75),
        round_caps=False,
    )


def paint_spring(canvas: Canvas, a: Point, b: Point, scale: float = 1.0) -> None:
    """A coil-over shock: a helical spring wound around a damper body and rod."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    body_end = (a[0] + dx * 0.58, a[1] + dy * 0.58)
    rod_start = (a[0] + dx * 0.45, a[1] + dy * 0.45)
    coils = max(4, round(length / (11 * scale)))
    amplitude = 8.0 * scale
    lead = 0.08
    pitch = (1 - 2 * lead) / coils

    def at(t: float, side: float) -> Point:
        return (a[0] + dx * t + nx * side, a[1] + dy * t + ny * side)

    # a helix seen from the side: short back strands, long front strands leaning forward
    back: list[tuple[Point, Point]] = []
    front: list[tuple[Point, Point]] = []
    for i in range(coils):
        t0 = lead + i * pitch
        front.append((at(t0, -amplitude), at(t0 + pitch * 0.5, amplitude)))
        back.append((at(t0 + pitch * 0.5, amplitude), at(t0 + pitch, -amplitude)))
    wire = max(2.0, 2.8 * scale)
    canvas.line(rod_start, b, max(2.0, 4 * scale) + 2, theme.BEAM_EDGE)
    canvas.line(rod_start, b, max(2.0, 4 * scale), theme.SPRING_ROD)
    for p, q in back:
        canvas.line(p, q, wire, theme.shade(theme.SPRING, 0.55))
    canvas.line(a, body_end, 11 * scale, theme.shade(theme.SPRING_BODY, 0.7))
    canvas.line(a, body_end, 7 * scale, theme.SPRING_BODY)
    canvas.line(a, at(lead, -amplitude), wire, theme.SPRING)
    canvas.line(at(1 - lead, -amplitude), b, wire, theme.SPRING)
    for p, q in front:
        canvas.line(p, q, wire + 2, theme.shade(theme.SPRING_BODY, 0.5))
    for p, q in front:
        canvas.line(p, q, wire, theme.SPRING)


def _paint_tyre(
    canvas: Canvas, center: Point, r: float, angle: float, squash: Squash | None
) -> None:
    cx, cy = center
    nx = ny = depth = 0.0
    if squash is not None:
        (nx, ny), depth = squash
        depth = min(depth, r * 0.2)
        if depth < 0.5:
            squash = None
    flat = r - depth if squash is not None else r * 2.0  # centre to the contact patch

    def reach(c: float, s: float) -> float:
        """How far the tyre reaches from the centre toward screen direction (c, -s)."""
        toward = c * nx - s * ny if squash is not None else 0.0
        return flat / toward if toward > 0.0 and flat / toward < r * 1.1 else r * 1.1

    def tyre(radius: float, colour: AnyColor) -> None:
        if squash is None or radius <= flat:
            canvas.circle(center, radius, colour)
            return
        ring: list[Point] = []
        for k in range(48):
            a = k * math.tau / 48
            c, s = math.cos(a), math.sin(a)
            rr = min(radius, reach(c, s))
            ring.append((cx + c * rr, cy - s * rr))
        canvas.polygon(ring, colour)

    # tread knobs stand slightly proud of the tyre and rotate with it; on the contact patch
    # they press flat into the ground
    treads = 18
    if r >= 10:
        knob = r * 0.07
        for k in range(treads):
            a = angle + k * math.tau / treads
            c, s = math.cos(a), math.sin(a)
            outer = min(r + knob * 0.35, reach(c, s))
            if outer <= r * 0.9:
                continue
            p0 = (cx + c * r * 0.9, cy - s * r * 0.9)
            p1 = (cx + c * outer, cy - s * outer)
            canvas.line(p0, p1, max(2.0, r * 0.2), theme.WHEEL, round_caps=False)
    tyre(r, theme.WHEEL)
    # sidewall: a lighter band with grooves between the knobs
    tyre(r * 0.86, theme.WHEEL_TREAD)
    tyre(r * 0.76, theme.shade(theme.WHEEL, 1.05))
    if squash is None:
        canvas.shade_sphere(center, r, gloss=0.15, strength=0.55)
    else:
        # keep the lighting inside the flattened tyre
        half = depth * 0.5
        canvas.shade_sphere((cx - nx * half, cy - ny * half), r - half, gloss=0.15, strength=0.55)
    if r >= 10:
        for k in range(treads):
            a = angle + (k + 0.5) * math.tau / treads
            c, s = math.cos(a), math.sin(a)
            outer = min(r * 0.97, reach(c, s))
            if outer <= r * 0.88:
                continue
            canvas.line(
                (cx + c * r * 0.86, cy - s * r * 0.86),
                (cx + c * outer, cy - s * outer),
                max(1.0, r * 0.03),
                theme.shade(theme.WHEEL, 0.7),
                round_caps=False,
            )


def paint_wheel(
    canvas: Canvas,
    center: Point,
    radius_px: float,
    angle: float,
    *,
    driven: bool,
    hub: bool = True,
    squash: Squash | None = None,
) -> None:
    """A wheel around ``center``. ``squash`` flattens the tyre where it meets the ground:
    the unit direction (screen space) toward the contact and how deep the tyre gives, px."""
    r = max(4.0, radius_px)
    cx, cy = center
    _paint_tyre(canvas, center, r, angle, squash)
    rim_r = r * 0.62
    canvas.circle(
        center,
        rim_r,
        theme.WHEEL_RIM,
        outline=theme.shade(theme.WHEEL_HUB, 0.8),
        outline_width=max(2, round(r * 0.06)),
    )
    canvas.circle(center, rim_r * 0.78, theme.shade(theme.WHEEL_RIM, 0.86))
    spoke_w = max(2.0, r * 0.1)
    for k in range(5):
        a = angle + k * math.tau / 5
        end = (cx + math.cos(a) * rim_r * 0.84, cy - math.sin(a) * rim_r * 0.84)
        canvas.line(center, end, spoke_w + 2, theme.shade(theme.WHEEL_HUB, 0.75))
        canvas.line(center, end, spoke_w, theme.WHEEL_RIM)
    canvas.shade_sphere(center, rim_r, gloss=0.85, strength=0.55)
    if r >= 10:
        # fixed sun glint on the upper right of the rim
        arc = [
            (cx + math.cos(t) * rim_r * 0.9, cy - math.sin(t) * rim_r * 0.9)
            for t in (math.radians(d) for d in range(20, 85, 8))
        ]
        canvas.polyline(arc, max(1.5, r * 0.05), theme.shade(theme.WHEEL_RIM, 1.3))
        arc = [
            (cx + math.cos(t) * r * 0.81, cy - math.sin(t) * r * 0.81)
            for t in (math.radians(d) for d in range(30, 80, 8))
        ]
        canvas.polyline(arc, max(1.5, r * 0.04), theme.shade(theme.WHEEL_TREAD, 1.25))
    if hub:
        paint_hub(canvas, center, r, angle, driven=driven)


def paint_hub(
    canvas: Canvas, center: Point, radius_px: float, angle: float, *, driven: bool
) -> None:
    """Axle cap drawn over the beams that meet at a wheel."""
    r = max(4.0, radius_px)
    if driven:
        teeth = 8
        outer, inner = r * 0.3, r * 0.22
        gear: list[Point] = []
        for k in range(teeth * 2):
            a = angle + k * math.pi / teeth
            rr = outer if k % 2 == 0 else inner
            gear.append((center[0] + math.cos(a) * rr, center[1] - math.sin(a) * rr))
        rim = [
            (center[0] + (x - center[0]) * 1.14, center[1] + (y - center[1]) * 1.14)
            for x, y in gear
        ]
        canvas.polygon(rim, theme.shade(theme.ACCENT_DARK, 0.8))
        canvas.polygon(gear, theme.ACCENT)
        canvas.circle(center, r * 0.15, theme.ACCENT_DARK)
        canvas.circle(
            (center[0] + r * 0.05, center[1] - r * 0.05),
            r * 0.06,
            theme.shade(theme.ACCENT, 1.3),
        )
    else:
        canvas.circle(
            center,
            r * 0.18,
            theme.WHEEL_HUB,
            outline=theme.shade(theme.WHEEL_HUB, 0.7),
            outline_width=2,
        )


def paint_node(canvas: Canvas, center: Point, radius_px: float) -> None:
    """A bolted pin joint: dark ring, steel cap, a bolt head and a glint."""
    r = max(3.0, radius_px)
    canvas.circle(
        center,
        r,
        theme.NODE,
        outline=theme.NODE_EDGE,
        outline_width=max(2, round(r * 0.28)),
    )
    if r >= 5:
        canvas.circle(center, r * 0.34, theme.shade(theme.NODE, 0.7))
        canvas.circle((center[0] + r * 0.22, center[1] - r * 0.22), r * 0.2, theme.HIGHLIGHT)
    canvas.shade_sphere(center, r, gloss=0.85, strength=0.8)


def paint_ballast(
    canvas: Canvas, center: Point, radius_px: float, units: int, angle: float = 0.0
) -> None:
    """A cast-iron weight block: bevelled edges lit from the upper right, a plate per unit."""
    half = max(4.0, radius_px)

    def corners(h: float) -> list[Point]:
        return [
            prims.rotated(center, (sx * h, sy * h), angle)
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]

    outer = corners(half)
    canvas.polygon(outer, theme.BALLAST_EDGE)
    inset = max(2.0, half * 0.2)
    bevel_out, bevel_in = corners(half - max(1.0, half * 0.08)), corners(half - inset)
    # top-left-right-bottom bevel faces: index pairs into the corner lists
    faces = ((0, 1, 1.35), (1, 2, 1.15), (2, 3, 0.7), (3, 0, 0.85))
    for p, q, tone in faces:
        canvas.polygon(
            [bevel_out[p], bevel_out[q], bevel_in[q], bevel_in[p]],
            theme.shade(theme.BALLAST, tone),
        )
    canvas.polygon(bevel_in, theme.BALLAST)
    inner = half - inset
    for k in range(units):
        t = (k + 1) / (units + 1) * 2 - 1
        p0 = prims.rotated(center, (-inner * 0.7, t * inner), angle)
        p1 = prims.rotated(center, (inner * 0.7, t * inner), angle)
        width = max(1.0, half * 0.12)
        canvas.line(p0, p1, width, theme.shade(theme.BALLAST, 0.75), round_caps=False)
        canvas.line(
            prims.rotated(p0, (0, -width * 0.5), angle),
            prims.rotated(p1, (0, -width * 0.5), angle),
            max(1.0, width * 0.4),
            theme.shade(theme.BALLAST, 1.3),
            round_caps=False,
        )
    if half >= 8:
        for corner in corners(inner * 0.78):
            canvas.circle(corner, max(1.2, half * 0.08), theme.shade(theme.BALLAST, 1.4))


def paint_battery_pack(
    canvas: Canvas,
    center: Point,
    radius_px: float,
    units: int,
    *,
    angle: float = 0.0,
    charge: float = 1.0,
) -> None:
    """A battery pack: a dark cell casing with a terminal on top and a green bar per pack,
    lit to the vehicle's ``charge`` (0 to 1)."""
    half = max(4.0, radius_px)
    hw, hh = half * 0.82, half

    def box(x0: float, y0: float, x1: float, y1: float) -> list[Point]:
        return [prims.rotated(center, p, angle) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]

    canvas.polygon(box(-hw * 0.4, -hh - half * 0.22, hw * 0.4, -hh + 1), theme.BATTERY_EDGE)
    canvas.polygon(box(-hw, -hh, hw, hh), theme.BATTERY_EDGE)
    rim = max(1.5, half * 0.14)
    canvas.polygon(box(-hw + rim, -hh + rim, hw - rim, hh - rim), theme.BATTERY_CASE)
    canvas.polygon(
        box(-hw + rim, -hh + rim, hw - rim, -hh + rim * 2), theme.shade(theme.BATTERY_CASE, 1.4)
    )
    units = max(1, units)
    gap = max(1.0, half * 0.1)
    inner_top, inner_bottom = -hh + rim * 2 + gap, hh - rim - gap
    slot = (inner_bottom - inner_top - gap * (units - 1)) / units
    for k in range(units):
        y1 = inner_bottom - k * (slot + gap)
        y0 = y1 - slot
        lit = max(0.0, min(1.0, charge * units - k))
        canvas.polygon(
            box(-hw + rim + gap, y0, hw - rim - gap, y1), theme.shade(theme.BATTERY_CELL, 0.3)
        )
        if lit > 0.0:
            x1 = -hw + rim + gap + (2 * (hw - rim - gap)) * lit
            canvas.polygon(box(-hw + rim + gap, y0, x1, y1), theme.BATTERY_CELL)


def paint_load(
    canvas: Canvas,
    center: Point,
    radius_px: float,
    load: tuple[int, int],
    *,
    angle: float = 0.0,
    charge: float = 1.0,
) -> bool:
    """Paint a node's ballast or battery packs (``load`` is their counts); False if it has
    neither."""
    ballast, batteries = load
    if ballast:
        paint_ballast(canvas, center, radius_px, ballast, angle)
    elif batteries:
        paint_battery_pack(canvas, center, radius_px, batteries, angle=angle, charge=charge)
    return bool(ballast or batteries)


def paint_core(canvas: Canvas, center: Point, radius_px: float, angle: float) -> None:
    """The driver: a racing helmet that turns with the vehicle, visor to the front."""
    r = max(5.0, radius_px)

    def at(x: float, y: float) -> Point:
        """Helmet coordinates (x forward, y up, radius 1) on screen."""
        return prims.rotated(center, (x * r, -y * r), angle)

    def arc(radius: float, start: float, end: float, steps: int = 9) -> list[Point]:
        spots = (math.radians(start + (end - start) * k / steps) for k in range(steps + 1))
        return [at(math.cos(a) * radius, math.sin(a) * radius) for a in spots]

    canvas.circle(center, r, theme.shade(theme.CORE_DARK, 0.5))
    shell = r * 0.92
    canvas.circle(center, shell, theme.CORE)
    # a pale chin guard and a twin stripe over the crown
    canvas.polygon([*arc(0.92, -20, -105), at(-0.1, -0.34), at(0.42, -0.3)], theme.HELMET_TRIM)
    canvas.polygon([*arc(0.92, 78, 122), *arc(0.74, 122, 78)], theme.HELMET_TRIM)
    canvas.polygon([*arc(0.68, 74, 126), *arc(0.6, 126, 74)], theme.HELMET_TRIM)
    # the visor: a dark frame, tinted glass and the sky across it
    frame = [*arc(0.98, 38, -20), at(0.2, -0.34), at(-0.12, -0.16), at(-0.1, 0.3), at(0.2, 0.52)]
    canvas.polygon(frame, theme.shade(theme.VISOR, 0.45))
    glass = [*arc(0.93, 31, -13), at(0.24, -0.23), at(0.0, -0.1), at(0.02, 0.24), at(0.26, 0.4)]
    canvas.polygon(glass, theme.VISOR)
    if r >= 8:
        canvas.polygon(
            [at(0.12, 0.27), at(0.32, 0.36), at(0.84, 0.38), at(0.9, 0.22), at(0.4, 0.16)],
            theme.VISOR_SHINE,
        )
        canvas.line(at(0.36, -0.12), at(0.72, -0.08), max(1.0, r * 0.07), (*theme.VISOR_SHINE, 110))
        canvas.circle(at(-0.36, 0.02), r * 0.13, theme.shade(theme.CORE_DARK, 0.6))
        canvas.circle(at(-0.36, 0.02), r * 0.07, theme.HELMET_TRIM)
    canvas.shade_sphere(center, r, gloss=0.9, strength=0.8)


def _sag_points(a: Point, b: Point, rest_px: float) -> list[Point]:
    """A cable from ``a`` to ``b`` bowing downward on screen when shorter than ``rest_px``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    span = math.hypot(dx, dy)
    sag = math.sqrt(max(0.0, rest_px * rest_px - span * span)) * 0.5
    steps = 12 if sag > 1 else 1
    return [
        (a[0] + dx * t, a[1] + dy * t + sag * 4 * t * (1 - t))
        for t in (i / steps for i in range(steps + 1))
    ]


def paint_rope(canvas: Canvas, a: Point, b: Point, rest_px: float, scale: float = 1.0) -> None:
    """A cable that sags (bows downward on screen) when its ends are closer than its length."""
    if math.hypot(b[0] - a[0], b[1] - a[1]) < 1:
        return
    points = _sag_points(a, b, rest_px)
    width = max(2.0, 3.2 * scale)
    canvas.polyline(points, width + 2, theme.ROPE_DARK)
    canvas.polyline(points, width, theme.ROPE)
    if width >= 3:
        step = width * 1.6
        for p, q in itertools.pairwise(points):
            seg = math.hypot(q[0] - p[0], q[1] - p[1])
            if seg < 1:
                continue
            ux, uy = (q[0] - p[0]) / seg, (q[1] - p[1]) / seg
            nx, ny = -uy, ux
            d = step / 2
            while d < seg:
                c = (p[0] + ux * d, p[1] + uy * d)
                h = width * 0.45
                canvas.line(
                    (c[0] - ux * h + nx * h, c[1] - uy * h + ny * h),
                    (c[0] + ux * h - nx * h, c[1] + uy * h - ny * h),
                    1.0,
                    theme.ROPE_DARK,
                )
                d += step
    for p in (a, b):
        canvas.circle(p, width * 0.9, theme.ROPE_DARK)


def paint_bungee(canvas: Canvas, a: Point, b: Point, rest_px: float, scale: float = 1.0) -> None:
    """A striped rubber cord: sags when slack, thins out as it stretches."""
    span = math.hypot(b[0] - a[0], b[1] - a[1])
    if span < 1:
        return
    stretch = max(1.0, span / max(rest_px, 1.0))
    width = max(2.0, 4.2 * scale / math.sqrt(stretch))
    points = _sag_points(a, b, rest_px)
    canvas.polyline(points, width + 2, theme.BUNGEE_DARK)
    canvas.polyline(points, width, theme.BUNGEE)
    stripes = max(2, round(span / max(6.0, 12 * scale)))
    for k in range(stripes):
        t = (k + 0.5) / stripes
        i = min(len(points) - 2, int(t * (len(points) - 1)))
        f = t * (len(points) - 1) - i
        p, q = points[i], points[i + 1]
        c = (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)
        canvas.circle(c, width * 0.42, theme.BUNGEE_STRIPE)
    for p in (a, b):
        canvas.circle(p, width * 0.95, theme.BUNGEE_DARK)


def paint_balloon(
    canvas: Canvas,
    anchor: Point,
    center: Point,
    radius_px: float,
    color: theme.Color,
) -> None:
    """A balloon at ``center`` on a gently curved string down to ``anchor``."""
    r = max(5.0, radius_px)
    knot = (center[0], center[1] + r * 1.12)
    dx, dy = knot[0] - anchor[0], knot[1] - anchor[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    string = [
        (
            anchor[0] + dx * t + nx * math.sin(t * math.pi * 2) * r * 0.18,
            anchor[1] + dy * t + ny * math.sin(t * math.pi * 2) * r * 0.18,
        )
        for t in (i / 10 for i in range(11))
    ]
    canvas.polyline(string, max(1.0, r * 0.08), theme.BALLOON_STRING)
    canvas.polygon(
        [
            (knot[0], knot[1] - r * 0.2),
            (knot[0] - r * 0.16, knot[1] + r * 0.08),
            (knot[0] + r * 0.16, knot[1] + r * 0.08),
        ],
        theme.shade(color, 0.7),
    )
    # a little fuller at the bottom than the top (screen y grows down)
    outline = [
        (
            center[0] + math.cos(t) * r * 0.9,
            center[1] + math.sin(t) * r * (1.05 + 0.08 * math.sin(t)),
        )
        for t in (i * math.tau / 28 for i in range(28))
    ]
    canvas.polygon(outline, theme.shade(color, 0.72))
    inner = [
        (center[0] + (x - center[0]) * 0.88, center[1] + (y - center[1]) * 0.88 - r * 0.04)
        for x, y in outline
    ]
    canvas.polygon(inner, color)
    canvas.circle((center[0] - r * 0.32, center[1] - r * 0.4), r * 0.2, (*theme.HIGHLIGHT, 150))
    canvas.shade_sphere((center[0], center[1] + r * 0.03), r * 0.92, gloss=0.75, strength=0.7)


def paint_gyro(
    canvas: Canvas,
    center: Point,
    radius_px: float,
    spin: float,
    effort: float = 0.0,
) -> None:
    """A gimballed rotor: a dark disc, a ring that glows with effort and a spinning bar."""
    r = max(6.0, radius_px)
    if effort > 0.05:
        canvas.glow(center, round(r * 1.8), theme.GYRO_RING, round(140 * min(1.0, effort)))
    canvas.circle(
        center,
        r,
        theme.GYRO,
        outline=theme.lerp_color(theme.shade(theme.GYRO_RING, 0.7), theme.GYRO_RING, effort),
        outline_width=max(2, round(r * 0.2)),
    )
    bar = r * 0.62
    dx, dy = math.cos(spin) * bar, math.sin(spin) * bar * 0.45
    canvas.line(
        (center[0] - dx, center[1] - dy),
        (center[0] + dx, center[1] + dy),
        max(2.0, r * 0.28),
        theme.GYRO_ROTOR,
    )
    canvas.circle(center, max(1.5, r * 0.2), theme.GYRO_RING)


def paint_piston(
    canvas: Canvas, a: Point, b: Point, cylinder_px: float, scale: float = 1.0
) -> None:
    """Hydraulic ram: a fixed-length cylinder at ``a`` and a chrome rod out to ``b``."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return
    ux, uy = dx / length, dy / length
    cyl = min(cylinder_px, length * 0.9)
    end = (a[0] + ux * cyl, a[1] + uy * cyl)
    rod_w = max(2.0, 4.5 * scale)
    body_w = max(5.0, 12 * scale)
    canvas.line(end, b, rod_w + 2, theme.BEAM_EDGE)
    canvas.line(end, b, rod_w, theme.PISTON_ROD)
    canvas.line(a, end, body_w + 2, theme.BEAM_EDGE)
    canvas.line(a, end, body_w, theme.PISTON_BODY)
    band = (a[0] + ux * cyl * 0.78, a[1] + uy * cyl * 0.78)
    band_end = (a[0] + ux * cyl * 0.9, a[1] + uy * cyl * 0.9)
    canvas.line(band, band_end, body_w, theme.PISTON_BAND, round_caps=False)
    canvas.shade_tube(end, b, rod_w + 2, gloss=0.95, strength=0.8)
    canvas.shade_tube(a, end, body_w + 2, gloss=0.6, strength=0.8)


def paint_wing(
    canvas: Canvas, a: Point, b: Point, width: float, fill: theme.Color = theme.WING
) -> None:
    """An airfoil from leading edge ``a`` to trailing edge ``b``, curved on the upper side."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    if ny > 0:  # camber faces up on screen
        nx, ny = -nx, -ny
    thick = max(3.0, width * 1.1)
    steps = 14
    upper: list[Point] = []
    lower: list[Point] = []
    for i in range(steps + 1):
        t = i / steps
        # NACA-ish thickness: blunt nose, thin tail
        half = thick * (1.4 * math.sqrt(t) - 1.3 * t - 0.1 * t * t) + 1.0
        camber = thick * 0.6 * t * (1 - t)
        cx, cy = a[0] + dx * t + nx * camber, a[1] + dy * t + ny * camber
        upper.append((cx + nx * half, cy + ny * half))
        lower.append((cx - nx * half * 0.55, cy - ny * half * 0.55))
    outline = upper + lower[::-1]
    canvas.polygon(outline, theme.WING_EDGE)
    inset = [
        (p[0] + (q[0] - p[0]) * 0.18, p[1] + (q[1] - p[1]) * 0.18)
        for p, q in zip(upper, lower, strict=True)
    ]
    inset_low = [
        (q[0] + (p[0] - q[0]) * 0.18, q[1] + (p[1] - q[1]) * 0.18)
        for p, q in zip(upper, lower, strict=True)
    ]
    canvas.polygon(inset + inset_low[::-1], fill)
    stripe = [
        (p[0] * 0.6 + q[0] * 0.4, p[1] * 0.6 + q[1] * 0.4)
        for p, q in zip(upper, lower, strict=True)
    ]
    canvas.polyline(stripe[2:-3], max(1.5, thick * 0.18), theme.WING_STRIPE)


def paint_skid(
    canvas: Canvas, a: Point, b: Point, width: float, fill: theme.Color = theme.SKID
) -> None:
    """A thick plate with hazard ticks along it."""
    canvas.line(a, b, width, theme.SKID_EDGE)
    inner = width - max(2.0, width * 0.28)
    canvas.line(a, b, inner, fill)
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < width * 2:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    tick = inner * 0.32
    count = max(1, int(length / (width * 1.6)))
    for k in range(count):
        t = (k + 0.5) / count
        c = (a[0] + dx * t, a[1] + dy * t)
        p0 = (c[0] - ux * tick + nx * tick, c[1] - uy * tick + ny * tick)
        p1 = (c[0] + ux * tick - nx * tick, c[1] + uy * tick - ny * tick)
        canvas.line(p0, p1, max(1.5, inner * 0.22), theme.SKID_STRIPE, round_caps=False)


def _paint_flame(
    canvas: Canvas,
    at: Callable[[float, float], Point],
    *,
    tail: float,
    size: float,
    half_w: float,
    flicker: float,
) -> None:
    """Rocket exhaust: a soft orange plume around a bright core with shock diamonds."""
    reach = size * (2.3 + 0.8 * flicker)
    with canvas.unlit():
        for t, spread, alpha in ((0.15, 1.5, 120), (0.45, 1.25, 90), (0.8, 0.95, 60)):
            canvas.glow(
                at(tail - reach * t, 0.0),
                max(4, round(size * spread / 4) * 4),
                theme.FLAME_OUTER,
                alpha,
            )
        for width, length, tone in (
            (0.95, 1.0, (*theme.FLAME_OUTER, 215)),
            (0.66, 0.74, (255, 186, 84, 235)),
            (0.38, 0.5, (*theme.FLAME_INNER, 255)),
        ):
            w, far = half_w * width, tail - reach * length
            belly = tail - reach * length * 0.3
            canvas.polygon(
                [at(tail, w * 0.75), at(belly, w), at((belly + far) / 2, w * 0.55), at(far, 0.0),
                 at((belly + far) / 2, -w * 0.55), at(belly, -w), at(tail, -w * 0.75)],
                tone,
            )  # fmt: skip
        for k in range(3):
            canvas.circle(
                at(tail - reach * (0.1 + 0.13 * k), 0.0),
                half_w * (0.26 - 0.05 * k),
                (255, 255, 244),
            )


def paint_thruster(
    canvas: Canvas,
    a: Point,
    b: Point,
    size: float,
    *,
    toward_b: bool,
    firing: bool = False,
    flicker: float = 0.0,
    spent: bool = False,
) -> Point:
    """A small rocket at the middle of link ``a``-``b``, nose toward the end it pushes to.

    Its nozzle glows while it burns; once burnt out it is a charred, empty tube. Returns
    where a number tag beside it goes."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return a
    ux, uy = (dx / length, dy / length) if toward_b else (-dx / length, -dy / length)
    nx, ny = -uy, ux
    mid = ((a[0] + b[0]) / 2, a[1] / 2 + b[1] / 2)
    half_len, half_w = size, size * 0.38

    def at(along: float, side: float) -> Point:
        return (mid[0] + ux * along + nx * side, mid[1] + uy * along + ny * side)

    tail = -half_len
    fin = theme.SPENT_DARK if spent else theme.ROCKET_DARK
    for side in (1, -1):
        canvas.polygon(
            [
                at(tail + size * 0.75, side * half_w * 0.9),
                at(tail + size * 0.15, side * half_w * 1.75),
                at(tail + size * 0.25, side * half_w * 0.9),
            ],
            fin,
        )
    if firing:
        _paint_flame(canvas, at, tail=tail, size=size, half_w=half_w, flicker=flicker)
    nozzle = [
        at(tail + size * 0.3, half_w * 0.5),
        at(tail, half_w * 0.8),
        at(tail, -half_w * 0.8),
        at(tail + size * 0.3, -half_w * 0.5),
    ]
    canvas.polygon(nozzle, theme.HOT_METAL if firing else theme.NOZZLE)
    if firing:
        canvas.glow(at(tail + size * 0.15, 0.0), max(2, round(size * 0.9)), theme.HOT_METAL, 140)
    body = [
        at(tail + size * 0.3, half_w),
        at(half_len * 0.45, half_w),
        at(half_len, 0.0),
        at(half_len * 0.45, -half_w),
        at(tail + size * 0.3, -half_w),
    ]
    canvas.polygon(body, theme.SPENT_DARK if spent else theme.ROCKET_DARK)
    inner = [
        at(tail + size * 0.38, half_w * 0.7),
        at(half_len * 0.42, half_w * 0.7),
        at(half_len * 0.82, 0.0),
        at(half_len * 0.42, -half_w * 0.7),
        at(tail + size * 0.38, -half_w * 0.7),
    ]
    canvas.polygon(inner, theme.SPENT if spent else theme.ROCKET)
    canvas.polygon(
        [
            at(half_len * 0.45, half_w * 0.7),
            at(half_len * 0.82, 0.0),
            at(half_len * 0.45, -half_w * 0.7),
        ],
        theme.SPENT_DARK if spent else theme.ROCKET_NOSE,
    )
    return at(0.0, -(half_w * 1.9 + 6))


def paint_rocket_tag(
    canvas: Canvas, font: pygame.font.Font, at: Point, number: int, *, used: bool = False
) -> None:
    """A rocket's place in the lighting order: a small numbered disc, dimmed once used."""
    w, h = font.size(str(number))
    radius = max(w, h) / 2 + 3
    fill = theme.BUTTON if used else theme.ROCKET_NOSE
    canvas.circle(at, radius, fill, outline=theme.ROCKET_DARK, outline_width=1)
    color = theme.TEXT_FAINT if used else theme.ROCKET_DARK
    canvas.text(font, str(number), at, color, anchor="center")


def paint_hinge(
    canvas: Canvas,
    center: Point,
    radius_px: float,
    *,
    clockwise: bool,
    on: bool = False,
) -> None:
    """A motor disc with an arrow showing which way it swings."""
    r = max(6.0, radius_px)
    canvas.circle(
        center,
        r,
        theme.HINGE,
        outline=theme.HINGE_RING if on else theme.shade(theme.HINGE_RING, 0.75),
        outline_width=max(2, round(r * 0.22)),
    )
    # arrow arc around the upper part of the disc
    arc_r = r * 0.55
    sweep = [math.radians(d) for d in range(200, -21, -20)]
    if not clockwise:
        sweep = [math.pi - a for a in sweep]
    pts = [(center[0] + math.cos(a) * arc_r, center[1] - math.sin(a) * arc_r) for a in sweep]
    canvas.polyline(pts, max(1.5, r * 0.16), theme.TEXT)
    tip, prev = pts[-1], pts[-2]
    ux, uy = tip[0] - prev[0], tip[1] - prev[1]
    n = math.hypot(ux, uy) or 1.0
    ux, uy = ux / n, uy / n
    head = r * 0.38
    canvas.polygon(
        [
            (tip[0] + ux * head * 0.6, tip[1] + uy * head * 0.6),
            (tip[0] - uy * head * 0.6, tip[1] + ux * head * 0.6),
            (tip[0] + uy * head * 0.6, tip[1] - ux * head * 0.6),
        ],
        theme.TEXT,
    )
