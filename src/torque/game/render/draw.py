"""Flat-vector drawing of terrain, runtime vehicles and editable designs.

Part painters (``paint_*``) work in screen pixels and are shared by the Run scene, the
Build scene and the toolbar icons, so a part looks the same everywhere.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Sequence
from functools import lru_cache

import pygame

from torque.domain.design import LinkKind, VehicleDesign, WheelKind, wheel_radius
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.game.render import prims
from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.ui import theme
from torque.game.ui.widgets import draw_pill, draw_text
from torque.physics.pickups import FuelBoxes
from torque.physics.terrain import FeatureKind, TerrainStream, ZoneKind
from torque.physics.vehicle import Vehicle

Point = tuple[float, float]
HeightFn = Callable[[float], float]

_GRASS_M = 0.22
_DECOR_CELL_M = 0.9


# ---- ground ---------------------------------------------------------------------------------


_PALETTES: dict[ZoneKind, theme.GroundPalette] = {
    ZoneKind.MEADOW: theme.MEADOW_GROUND,
    ZoneKind.HILLS: theme.HILLS_GROUND,
    ZoneKind.ROCKS: theme.ROCKS_GROUND,
    ZoneKind.BADLANDS: theme.BADLANDS_GROUND,
    ZoneKind.CANYON: theme.CANYON_GROUND,
    ZoneKind.JUMPS: theme.JUMPS_GROUND,
}


def ground_palette(kind: ZoneKind) -> theme.GroundPalette:
    return _PALETTES[kind]


_BLEND_M = 8.0
_BLEND_STEPS = 12
_STRATA_DEPTHS = (0.7, 2.4)


@lru_cache(maxsize=256)
def _blended(a: ZoneKind, b: ZoneKind, step: int) -> theme.GroundPalette:
    pa, pb = _PALETTES[a], _PALETTES[b]
    t = step / _BLEND_STEPS
    mix = theme.lerp_color
    return theme.GroundPalette(
        mix(pa.cap, pb.cap, t),
        mix(pa.cap_light, pb.cap_light, t),
        mix(pa.cap_dark, pb.cap_dark, t),
        mix(pa.top, pb.top, t),
        mix(pa.mid, pb.mid, t),
        mix(pa.deep, pb.deep, t),
        mix(pa.pebble, pb.pebble, t),
        tufts=pa.tufts if t < 0.5 else pb.tufts,
    )


def _palette_at(terrain: TerrainStream, x: float) -> theme.GroundPalette:
    """Zone palette at ``x``, cross-faded in a few steps around zone boundaries."""
    gen = terrain.generator
    zone = gen.zone_at(x)
    half = _BLEND_M / 2
    if zone.index > 0 and x < zone.start + half:
        prev = gen.plan.zone(zone.index - 1)
        t = 0.5 + (x - zone.start) / _BLEND_M
        return _blended(prev.kind, zone.kind, round(t * _BLEND_STEPS))
    if x > zone.end - half:
        nxt = gen.plan.zone(zone.index + 1)
        t = 0.5 - (zone.end - x) / _BLEND_M
        return _blended(zone.kind, nxt.kind, round(t * _BLEND_STEPS))
    return _blended(zone.kind, zone.kind, 0)


def draw_terrain(surface: pygame.Surface, camera: Camera, terrain: TerrainStream) -> None:
    """Visible ground: far canyon wall, zone-coloured strata and cap, then the rocks."""
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    points = [p for chunk in terrain.chunks for p in chunk.points if x0 <= p[0] <= x1]
    if len(points) < 2:
        return
    gen = terrain.generator
    rocks = [_rock_height(terrain, x) for x, _ in points]
    ground = [(x, y - r) for (x, y), r in zip(points, rocks, strict=True)]
    hills = [gen.hill_height(x) for x, _ in points]
    _draw_far_wall(surface, camera, ground, hills, _palette_at(terrain, points[0][0]))

    start = 0
    palette = _palette_at(terrain, points[0][0])
    for i in range(1, len(points)):
        here = _palette_at(terrain, (points[i - 1][0] + points[i][0]) / 2)
        if here is not palette:
            draw_ground(surface, camera, ground[start:i], gen.height, palette, base=hills[start:i])
            start, palette = i - 1, here
    draw_ground(surface, camera, ground[start:], gen.height, palette, base=hills[start:])
    _draw_rocks(surface, camera, terrain, x0, x1)


def _rock_height(terrain: TerrainStream, x: float) -> float:
    feature = terrain.generator.feature_at(x)
    if feature is None or feature.kind is not FeatureKind.ROCKS:
        return 0.0
    return terrain.generator.feature_height(x)


def _draw_far_wall(
    surface: pygame.Surface,
    camera: Camera,
    ground: Sequence[Point],
    hills: Sequence[float],
    palette: theme.GroundPalette,
) -> None:
    """Back wall seen through ditches and gaps (where the ground dips below the hills)."""
    if all(y >= h - 0.05 for (_, y), h in zip(ground, hills, strict=True)):
        return
    bottom = surface.get_height() + 10
    line = [camera.world_to_screen(x, max(y, h)) for (x, y), h in zip(ground, hills, strict=True)]
    color = theme.shade(theme.lerp_color(palette.mid, palette.deep, 0.5), 0.72)
    prims.polygon(surface, [(line[0][0], bottom), *line, (line[-1][0], bottom)], color)


def draw_ground(
    surface: pygame.Surface,
    camera: Camera,
    points: Sequence[Point],
    height: HeightFn,
    palette: theme.GroundPalette = theme.MEADOW_GROUND,
    *,
    base: Sequence[float] | None = None,
) -> None:
    """Capped, layered soil below the polyline ``points`` (world metres).

    ``base`` gives the smooth hill height at each point; the deeper strata follow it rather
    than the surface, so features cut through the layers like exposed rock.
    """
    if len(points) < 2:
        return
    bottom = surface.get_height() + 10
    hills = base if base is not None else [y for _, y in points]
    layers = [(palette.top, [camera.world_to_screen(x, y) for x, y in points])]
    for depth, color in zip(_STRATA_DEPTHS, (palette.mid, palette.deep), strict=True):
        line = [
            camera.world_to_screen(x, min(y - 0.25, h - depth))
            for (x, y), h in zip(points, hills, strict=True)
        ]
        layers.append((color, line))
    for color, line in layers:
        if min(p[1] for p in line) > bottom:
            continue
        prims.polygon(surface, [(line[0][0], bottom), *line, (line[-1][0], bottom)], color)

    _draw_pebbles(
        surface, camera, x0=points[0][0], x1=points[-1][0], height=height, base=palette.pebble
    )

    top = [camera.world_to_screen(x, y) for x, y in points]
    under = [camera.world_to_screen(x, y - _GRASS_M) for x, y in points]
    prims.polygon(surface, [*top, *reversed(under)], palette.cap)
    edge = max(2.0, camera.scale(0.05))
    prims.polyline(surface, under, edge, palette.cap_dark)
    prims.polyline(surface, top, max(2.0, camera.scale(0.04)), palette.cap_light)
    if palette.tufts:
        _draw_tufts(
            surface, camera, x0=points[0][0], x1=points[-1][0], height=height, palette=palette
        )


def _draw_rocks(
    surface: pygame.Surface, camera: Camera, terrain: TerrainStream, x0: float, x1: float
) -> None:
    gen = terrain.generator
    if gen.config.amplitude_scale == 0.0:
        return
    for zone in gen.plan.zones_between(max(x0, gen.config.start_pad_m), x1):
        for feature in zone.features:
            if feature.kind is not FeatureKind.ROCKS or feature.end < x0 or feature.start > x1:
                continue
            for k, rock in enumerate(_split_rocks(feature.knots)):
                _draw_rock(surface, camera, gen.hill_height, rock, k)


def _split_rocks(knots: Sequence[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Individual rocks: runs of knots between zero-height knots."""
    rocks: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    for x, h in knots:
        if h == 0.0:
            if len(current) > 0:
                current.append((x, 0.0))
                rocks.append(current)
            current = [(x, 0.0)]
        else:
            current.append((x, h))
    return rocks


def _draw_rock(
    surface: pygame.Surface,
    camera: Camera,
    hill: HeightFn,
    knots: Sequence[tuple[float, float]],
    salt: int,
) -> None:
    sink = 0.0
    top = [camera.world_to_screen(x, hill(x) + h) for x, h in knots]
    left, right = knots[0][0], knots[-1][0]
    base = [
        camera.world_to_screen(right, hill(right) - sink),
        camera.world_to_screen(left, hill(left) - sink),
    ]
    color = theme.shade(theme.ROCK, 0.85 + 0.25 * hash01(round(left * 100), salt))
    prims.polygon(surface, [*top, *base], theme.shade(color, 0.62))
    inset = max(1.5, camera.scale(0.04))
    inner = [(x, y + inset) for x, y in top[1:-1]]
    if len(inner) >= 2:
        prims.polygon(surface, [top[0], *inner, top[-1], *base], color)
        peak = max(range(len(top)), key=lambda i: -top[i][1])
        prims.polyline(
            surface, top[: peak + 1], max(1.5, camera.scale(0.03)), theme.shade(color, 1.25)
        )


def _cells(x0: float, x1: float) -> range:
    return range(math.floor(x0 / _DECOR_CELL_M), math.ceil(x1 / _DECOR_CELL_M))


def _draw_pebbles(
    surface: pygame.Surface,
    camera: Camera,
    *,
    x0: float,
    x1: float,
    height: HeightFn,
    base: theme.Color,
) -> None:
    for i in _cells(x0, x1):
        if hash01(i, 11) > 0.45:
            continue
        x = (i + hash01(i, 12)) * _DECOR_CELL_M
        depth = 0.45 + 2.2 * hash01(i, 13)
        size = camera.scale(0.05 + 0.08 * hash01(i, 14))
        cx, cy = camera.world_to_screen(x, height(x) - depth)
        if cy > surface.get_height() + size:
            continue
        rect = pygame.Rect(0, 0, round(size * 2.2), round(size * 1.4))
        rect.center = (round(cx), round(cy))
        color = theme.shade(base, 0.8 + 0.25 * hash01(i, 15) - 0.25 * (depth > 1.5))
        pygame.draw.ellipse(surface, theme.shade(base, 0.62), rect.move(0, 2))
        pygame.draw.ellipse(surface, color, rect)


def _draw_tufts(
    surface: pygame.Surface,
    camera: Camera,
    *,
    x0: float,
    x1: float,
    height: HeightFn,
    palette: theme.GroundPalette,
) -> None:
    blade = camera.scale(0.16)
    if blade < 3:
        return
    for i in _cells(x0, x1):
        if hash01(i, 21) > 0.55:
            continue
        x = (i + hash01(i, 22)) * _DECOR_CELL_M
        bx, by = camera.world_to_screen(x, height(x))
        h = blade * (0.7 + 0.6 * hash01(i, 23))
        for k, lean in enumerate((-0.45, 0.0, 0.4)):
            color = palette.cap_light if k == 1 else palette.cap
            tip = (bx + lean * h + (k - 1) * 2, by - h * (1.0 if k == 1 else 0.75))
            prims.polygon(
                surface,
                [(bx + (k - 1) * 3 - 2, by + 1), tip, (bx + (k - 1) * 3 + 2, by + 1)],
                color,
            )


def draw_distance_markers(
    surface: pygame.Surface,
    camera: Camera,
    terrain: TerrainStream,
    fonts: theme.Fonts,
    start_x: float,
    *,
    best_m: float | None = None,
) -> None:
    x0, x1 = camera.visible_x_range()
    step = 10
    first = math.ceil((x0 - start_x) / step) * step
    for d in range(max(0, first), int(x1 - start_x) + 1, step):
        x = start_x + d
        ground = terrain.generator.height(x)
        if d % 50:
            a = camera.world_to_screen(x, ground - 0.05)
            b = camera.world_to_screen(x, ground + 0.35)
            prims.line(surface, a, b, max(2.0, camera.scale(0.05)), theme.shade(theme.MARKER, 1.4))
            continue
        top = _flag_post(surface, camera, x, ground, theme.FLAG if d else theme.TEXT)
        label = "START" if d == 0 else f"{d} m"
        draw_pill(surface, fonts.label, label, (top[0], top[1] - 18), theme.PANEL, alpha=200)

    if best_m is not None and best_m > 1.0:
        x = start_x + best_m
        if x0 <= x <= x1:
            top = _flag_post(surface, camera, x, terrain.generator.height(x), theme.ACCENT)
            draw_pill(
                surface,
                fonts.label,
                f"BEST {best_m:.0f} m",
                (top[0], top[1] - 18),
                theme.ACCENT,
                text_color=theme.PANEL,
            )


def draw_zone_signs(
    surface: pygame.Surface, camera: Camera, terrain: TerrainStream, fonts: theme.Fonts
) -> None:
    """A sign post at the entrance of every zone in view."""
    x0, x1 = camera.visible_x_range(margin_m=4.0)
    gen = terrain.generator
    for zone in gen.plan.zones_between(max(x0, gen.config.start_pad_m), x1):
        if zone.index == 0 or not x0 <= zone.start <= x1:
            continue
        x = zone.start
        ground = gen.height(x)
        base = camera.world_to_screen(x, ground - 0.05)
        top = camera.world_to_screen(x, ground + 2.3)
        post_w = max(2.0, camera.scale(0.08))
        prims.line(surface, base, top, post_w, theme.MARKER)
        title = zone.display_name.upper()
        level = "REST" if zone.level == 0 else f"LV {zone.level}"
        title_w, title_h = fonts.label.size(title)
        level_w, _ = fonts.label.size(level)
        board = pygame.Rect(0, 0, title_w + level_w + 38, title_h + 14)
        board.midbottom = (round(top[0]), round(top[1]) + 4)
        palette = ground_palette(zone.kind)
        prims.drop_shadow(surface, board, 6, blur=6, offset=(0, 3), alpha=80)
        prims.rounded_rect(
            surface, board, (*theme.PANEL, 235), 6, border=(*palette.cap, 255), border_width=2
        )
        draw_text(
            surface, fonts.label, title, (board.x + 12, board.centery), theme.TEXT, anchor="midleft"
        )
        draw_text(
            surface,
            fonts.label,
            level,
            (board.right - 10, board.centery),
            palette.cap_light,
            anchor="midright",
        )


_BOX_W_M = 0.8
_BOX_H_M = 0.6
_BOLT = ((0.1, -0.42), (-0.16, 0.04), (0.0, 0.04), (-0.08, 0.42), (0.18, -0.06), (0.02, -0.06))
"""Lightning bolt on a fuel box, in box half-sizes (x right, y down)."""


def draw_fuel_boxes(surface: pygame.Surface, camera: Camera, fuel: FuelBoxes) -> None:
    """Fuel boxes in view: a battery crate with a bolt, or a faint outline once taken."""
    x0, x1 = camera.visible_x_range(margin_m=1.0)
    for box in fuel.between(x0, x1):
        cx, base_y = camera.world_to_screen(box.x, box.y)
        w, h = camera.scale(_BOX_W_M), camera.scale(_BOX_H_M)
        body = pygame.Rect(0, 0, max(6, round(w)), max(5, round(h)))
        body.midbottom = (round(cx), round(base_y) + 1)
        if box.collected:
            corners = [body.topleft, body.topright, body.bottomright, body.bottomleft]
            prims.polygon(surface, corners, (*theme.TEXT, 40))
            continue
        glow = prims.radial_glow(round(w * 1.1), theme.OK, 70)
        surface.blit(glow, glow.get_rect(center=body.center))
        cap = pygame.Rect(0, 0, max(3, round(w * 0.3)), max(2, round(h * 0.14)))
        cap.midbottom = (body.centerx, body.top + 1)
        radius = max(2, round(h * 0.16))
        prims.rounded_rect(surface, cap, (*theme.MARKER, 255), max(1, radius // 2))
        prims.rounded_rect(
            surface, body, (*theme.OK, 255), radius, border=(*theme.MARKER, 255), border_width=2
        )
        half_w, half_h = body.width / 2, body.height / 2
        bolt = [(body.centerx + bx * half_w, body.centery + by * half_h) for bx, by in _BOLT]
        prims.polygon(surface, bolt, theme.PANEL)


def _flag_post(
    surface: pygame.Surface, camera: Camera, x: float, ground: float, color: theme.Color
) -> Point:
    base = camera.world_to_screen(x, ground - 0.05)
    top = camera.world_to_screen(x, ground + 1.7)
    prims.line(surface, base, top, max(2.0, camera.scale(0.06)), theme.MARKER)
    flag_w, flag_h = camera.scale(0.6), camera.scale(0.36)
    prims.polygon(
        surface,
        [top, (top[0] + flag_w, top[1] + flag_h / 2), (top[0], top[1] + flag_h)],
        color,
    )
    return top


# ---- part painters (screen space) ----------------------------------------------------------


def _zoom(radius_px: float, reference: float) -> float:
    return max(0.5, min(2.5, radius_px / reference))


def paint_beam(
    surface: pygame.Surface,
    a: Point,
    b: Point,
    width: float,
    fill: theme.Color = theme.BEAM,
    *,
    broken: bool = False,
) -> None:
    if broken:
        prims.line(surface, a, b, max(2.0, width * 0.6), theme.BEAM_BROKEN)
        return
    prims.line(surface, a, b, width, theme.BEAM_EDGE)
    inner = width - max(2.0, width * 0.3)
    prims.line(surface, a, b, inner, fill)
    if inner >= 4:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        # shine on the upper side of the girder
        nx, ny = -dy / length, dx / length
        if ny > 0:
            nx, ny = -nx, -ny
        off = inner * 0.22
        prims.line(
            surface,
            (a[0] + nx * off, a[1] + ny * off),
            (b[0] + nx * off, b[1] + ny * off),
            max(1.0, inner * 0.18),
            theme.lerp_color(fill, theme.BEAM_SHINE, 0.7),
            round_caps=False,
        )


def paint_spring(surface: pygame.Surface, a: Point, b: Point, scale: float = 1.0) -> None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    body_end = (a[0] + dx * 0.58, a[1] + dy * 0.58)
    rod_start = (a[0] + dx * 0.45, a[1] + dy * 0.45)
    prims.line(surface, rod_start, b, max(2.0, 4 * scale), theme.SPRING_ROD)
    prims.line(surface, a, body_end, 11 * scale, theme.shade(theme.SPRING_BODY, 0.7))
    prims.line(surface, a, body_end, 7 * scale, theme.SPRING_BODY)

    coils = max(5, round(length / (9 * scale)))
    amplitude = 8.0 * scale
    lead = 0.08
    points: list[Point] = [a]
    for i in range(coils + 1):
        t = lead + (1 - 2 * lead) * i / coils
        side = 0.0 if i in (0, coils) else (amplitude if i % 2 else -amplitude)
        points.append((a[0] + dx * t + nx * side, a[1] + dy * t + ny * side))
    points.append(b)
    prims.polyline(surface, points, max(2.0, 2.6 * scale), theme.SPRING)


def paint_wheel(
    surface: pygame.Surface,
    center: Point,
    radius_px: float,
    angle: float,
    *,
    driven: bool,
    hub: bool = True,
) -> None:
    r = max(4.0, radius_px)
    prims.circle(surface, center, r, theme.WHEEL)
    # tread blocks rotate with the tyre
    treads = 16
    tread_w = max(2.0, r * 0.14)
    for k in range(treads):
        a = angle + k * math.tau / treads
        c, s = math.cos(a), math.sin(a)
        p0 = (center[0] + c * r * 0.84, center[1] - s * r * 0.84)
        p1 = (center[0] + c * r * 0.99, center[1] - s * r * 0.99)
        prims.line(surface, p0, p1, tread_w, theme.WHEEL_TREAD, round_caps=False)
    rim_r = r * 0.62
    prims.circle(
        surface,
        center,
        rim_r,
        theme.WHEEL_RIM,
        outline=theme.WHEEL_HUB,
        outline_width=max(2, round(r * 0.06)),
    )
    spoke_w = max(2.0, r * 0.08)
    for k in range(5):
        a = angle + k * math.tau / 5
        end = (center[0] + math.cos(a) * rim_r * 0.82, center[1] - math.sin(a) * rim_r * 0.82)
        prims.line(surface, center, end, spoke_w, theme.WHEEL_HUB)
    if hub:
        paint_hub(surface, center, r, angle, driven=driven)


def paint_hub(
    surface: pygame.Surface, center: Point, radius_px: float, angle: float, *, driven: bool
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
        prims.polygon(surface, gear, theme.ACCENT)
        prims.circle(surface, center, r * 0.13, theme.ACCENT_DARK)
    else:
        prims.circle(
            surface,
            center,
            r * 0.18,
            theme.WHEEL_HUB,
            outline=theme.shade(theme.WHEEL_HUB, 0.7),
            outline_width=2,
        )


def paint_node(surface: pygame.Surface, center: Point, radius_px: float) -> None:
    r = max(3.0, radius_px)
    prims.circle(
        surface,
        center,
        r,
        theme.NODE,
        outline=theme.NODE_EDGE,
        outline_width=max(2, round(r * 0.3)),
    )
    if r >= 5:
        prims.circle(
            surface, (center[0] - r * 0.15, center[1] - r * 0.15), r * 0.25, theme.HIGHLIGHT
        )


def paint_ballast(
    surface: pygame.Surface, center: Point, radius_px: float, units: int, angle: float = 0.0
) -> None:
    half = max(4.0, radius_px)
    corners = [
        prims.rotated(center, (sx * half, sy * half), angle)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    prims.polygon(surface, corners, theme.BALLAST_EDGE)
    inset = max(2.0, half * 0.22)
    inner = [
        prims.rotated(center, (sx * (half - inset), sy * (half - inset)), angle)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    prims.polygon(surface, inner, theme.BALLAST)
    # weight plates: one stripe per unit
    for k in range(units):
        t = (k + 1) / (units + 1) * 2 - 1
        p0 = prims.rotated(center, (-(half - inset) * 0.8, t * (half - inset)), angle)
        p1 = prims.rotated(center, ((half - inset) * 0.8, t * (half - inset)), angle)
        prims.line(
            surface,
            p0,
            p1,
            max(1.0, half * 0.09),
            theme.shade(theme.BALLAST, 1.25),
            round_caps=False,
        )


def paint_core(surface: pygame.Surface, center: Point, radius_px: float, angle: float) -> None:
    r = max(5.0, radius_px)
    prims.circle(
        surface,
        center,
        r,
        theme.CORE,
        outline=theme.CORE_DARK,
        outline_width=max(2, round(r * 0.14)),
    )
    # helmet stripe across the top
    prims.line(
        surface,
        prims.rotated(center, (-r * 0.15, -r * 0.92), angle),
        prims.rotated(center, (-r * 0.15, r * 0.92), angle),
        max(2.0, r * 0.18),
        theme.shade(theme.CORE, 1.3),
        round_caps=False,
    )
    visor_c = prims.rotated(center, (r * 0.36, -r * 0.08), angle)
    prims.circle(surface, visor_c, r * 0.46, theme.VISOR)
    shine = prims.rotated(center, (r * 0.46, -r * 0.24), angle)
    prims.circle(surface, shine, r * 0.13, theme.VISOR_SHINE)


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


def paint_rope(
    surface: pygame.Surface, a: Point, b: Point, rest_px: float, scale: float = 1.0
) -> None:
    """A cable that sags (bows downward on screen) when its ends are closer than its length."""
    if math.hypot(b[0] - a[0], b[1] - a[1]) < 1:
        return
    points = _sag_points(a, b, rest_px)
    width = max(2.0, 3.2 * scale)
    prims.polyline(surface, points, width + 2, theme.ROPE_DARK)
    prims.polyline(surface, points, width, theme.ROPE)
    for p in (a, b):
        prims.circle(surface, p, width * 0.9, theme.ROPE_DARK)


def paint_bungee(
    surface: pygame.Surface, a: Point, b: Point, rest_px: float, scale: float = 1.0
) -> None:
    """A striped rubber cord: sags when slack, thins out as it stretches."""
    span = math.hypot(b[0] - a[0], b[1] - a[1])
    if span < 1:
        return
    stretch = max(1.0, span / max(rest_px, 1.0))
    width = max(2.0, 4.2 * scale / math.sqrt(stretch))
    points = _sag_points(a, b, rest_px)
    prims.polyline(surface, points, width + 2, theme.BUNGEE_DARK)
    prims.polyline(surface, points, width, theme.BUNGEE)
    stripes = max(2, round(span / max(6.0, 12 * scale)))
    for k in range(stripes):
        t = (k + 0.5) / stripes
        i = min(len(points) - 2, int(t * (len(points) - 1)))
        f = t * (len(points) - 1) - i
        p, q = points[i], points[i + 1]
        c = (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f)
        prims.circle(surface, c, width * 0.42, theme.BUNGEE_STRIPE)
    for p in (a, b):
        prims.circle(surface, p, width * 0.95, theme.BUNGEE_DARK)


def paint_balloon(
    surface: pygame.Surface,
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
    prims.polyline(surface, string, max(1.0, r * 0.08), theme.BALLOON_STRING)
    prims.polygon(
        surface,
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
    prims.polygon(surface, outline, theme.shade(color, 0.72))
    inner = [
        (center[0] + (x - center[0]) * 0.88, center[1] + (y - center[1]) * 0.88 - r * 0.04)
        for x, y in outline
    ]
    prims.polygon(surface, inner, color)
    prims.circle(
        surface, (center[0] - r * 0.32, center[1] - r * 0.4), r * 0.2, (*theme.HIGHLIGHT, 150)
    )


def paint_gyro(
    surface: pygame.Surface,
    center: Point,
    radius_px: float,
    spin: float,
    effort: float = 0.0,
) -> None:
    """A gimballed rotor: a dark disc, a ring that glows with effort and a spinning bar."""
    r = max(6.0, radius_px)
    if effort > 0.05:
        glow = prims.radial_glow(round(r * 1.8), theme.GYRO_RING, round(140 * min(1.0, effort)))
        surface.blit(glow, glow.get_rect(center=(round(center[0]), round(center[1]))))
    prims.circle(
        surface,
        center,
        r,
        theme.GYRO,
        outline=theme.lerp_color(theme.shade(theme.GYRO_RING, 0.7), theme.GYRO_RING, effort),
        outline_width=max(2, round(r * 0.2)),
    )
    bar = r * 0.62
    dx, dy = math.cos(spin) * bar, math.sin(spin) * bar * 0.45
    prims.line(
        surface,
        (center[0] - dx, center[1] - dy),
        (center[0] + dx, center[1] + dy),
        max(2.0, r * 0.28),
        theme.GYRO_ROTOR,
    )
    prims.circle(surface, center, max(1.5, r * 0.2), theme.GYRO_RING)


def paint_piston(
    surface: pygame.Surface, a: Point, b: Point, cylinder_px: float, scale: float = 1.0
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
    prims.line(surface, end, b, rod_w + 2, theme.BEAM_EDGE)
    prims.line(surface, end, b, rod_w, theme.PISTON_ROD)
    prims.line(surface, a, end, body_w + 2, theme.BEAM_EDGE)
    prims.line(surface, a, end, body_w, theme.PISTON_BODY)
    band = (a[0] + ux * cyl * 0.78, a[1] + uy * cyl * 0.78)
    band_end = (a[0] + ux * cyl * 0.9, a[1] + uy * cyl * 0.9)
    prims.line(surface, band, band_end, body_w, theme.PISTON_BAND, round_caps=False)


def paint_wing(
    surface: pygame.Surface, a: Point, b: Point, width: float, fill: theme.Color = theme.WING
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
    prims.polygon(surface, outline, theme.WING_EDGE)
    inset = [
        (p[0] + (q[0] - p[0]) * 0.18, p[1] + (q[1] - p[1]) * 0.18)
        for p, q in zip(upper, lower, strict=True)
    ]
    inset_low = [
        (q[0] + (p[0] - q[0]) * 0.18, q[1] + (p[1] - q[1]) * 0.18)
        for p, q in zip(upper, lower, strict=True)
    ]
    prims.polygon(surface, inset + inset_low[::-1], fill)
    stripe = [
        (p[0] * 0.6 + q[0] * 0.4, p[1] * 0.6 + q[1] * 0.4)
        for p, q in zip(upper, lower, strict=True)
    ]
    prims.polyline(surface, stripe[2:-3], max(1.5, thick * 0.18), theme.WING_STRIPE)


def paint_skid(
    surface: pygame.Surface, a: Point, b: Point, width: float, fill: theme.Color = theme.SKID
) -> None:
    """A thick plate with hazard ticks along it."""
    prims.line(surface, a, b, width, theme.SKID_EDGE)
    inner = width - max(2.0, width * 0.28)
    prims.line(surface, a, b, inner, fill)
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
        prims.line(surface, p0, p1, max(1.5, inner * 0.22), theme.SKID_STRIPE, round_caps=False)


def paint_thruster(
    surface: pygame.Surface,
    a: Point,
    b: Point,
    size: float,
    *,
    toward_b: bool,
    firing: bool = False,
    flicker: float = 0.0,
) -> None:
    """A small rocket at the middle of link ``a``-``b``, nose toward the end it pushes to."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return
    ux, uy = (dx / length, dy / length) if toward_b else (-dx / length, -dy / length)
    nx, ny = -uy, ux
    mid = ((a[0] + b[0]) / 2, a[1] / 2 + b[1] / 2)
    half_len, half_w = size, size * 0.38

    def at(along: float, side: float) -> Point:
        return (mid[0] + ux * along + nx * side, mid[1] + uy * along + ny * side)

    tail = -half_len
    if firing:
        reach = size * (1.5 + 0.5 * flicker)
        prims.polygon(
            surface,
            [at(tail, half_w * 0.75), at(tail - reach, 0.0), at(tail, -half_w * 0.75)],
            theme.FLAME_OUTER,
        )
        prims.polygon(
            surface,
            [at(tail, half_w * 0.4), at(tail - reach * 0.6, 0.0), at(tail, -half_w * 0.4)],
            theme.FLAME_INNER,
        )
    nozzle = [
        at(tail + size * 0.3, half_w * 0.5),
        at(tail, half_w * 0.8),
        at(tail, -half_w * 0.8),
        at(tail + size * 0.3, -half_w * 0.5),
    ]
    prims.polygon(surface, nozzle, theme.NOZZLE)
    body = [
        at(tail + size * 0.3, half_w),
        at(half_len * 0.45, half_w),
        at(half_len, 0.0),
        at(half_len * 0.45, -half_w),
        at(tail + size * 0.3, -half_w),
    ]
    prims.polygon(surface, body, theme.ROCKET_DARK)
    inner = [
        at(tail + size * 0.38, half_w * 0.7),
        at(half_len * 0.42, half_w * 0.7),
        at(half_len * 0.82, 0.0),
        at(half_len * 0.42, -half_w * 0.7),
        at(tail + size * 0.38, -half_w * 0.7),
    ]
    prims.polygon(surface, inner, theme.ROCKET)
    prims.polygon(
        surface,
        [
            at(half_len * 0.45, half_w * 0.7),
            at(half_len * 0.82, 0.0),
            at(half_len * 0.45, -half_w * 0.7),
        ],
        theme.ROCKET_NOSE,
    )


def paint_hinge(
    surface: pygame.Surface,
    center: Point,
    radius_px: float,
    *,
    clockwise: bool,
    on: bool = False,
) -> None:
    """A motor disc with an arrow showing which way it swings."""
    r = max(6.0, radius_px)
    prims.circle(
        surface,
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
    prims.polyline(surface, pts, max(1.5, r * 0.16), theme.TEXT)
    tip, prev = pts[-1], pts[-2]
    ux, uy = tip[0] - prev[0], tip[1] - prev[1]
    n = math.hypot(ux, uy) or 1.0
    ux, uy = ux / n, uy / n
    head = r * 0.38
    prims.polygon(
        surface,
        [
            (tip[0] + ux * head * 0.6, tip[1] + uy * head * 0.6),
            (tip[0] - uy * head * 0.6, tip[1] + ux * head * 0.6),
            (tip[0] + uy * head * 0.6, tip[1] - ux * head * 0.6),
        ],
        theme.TEXT,
    )


@lru_cache(maxsize=64)
def _shadow_ellipse(width: int, height: int) -> pygame.Surface:
    blur = max(2, height // 2)
    surf = pygame.Surface((width + 4 * blur, height + 4 * blur), pygame.SRCALPHA)
    pygame.draw.ellipse(surf, (10, 16, 24, 110), (2 * blur, 2 * blur, width, height))
    return pygame.transform.gaussian_blur(surf, blur)


def _draw_contact_shadow(
    surface: pygame.Surface,
    camera: Camera,
    *,
    x: float,
    y_bottom: float,
    half_w: float,
    height: HeightFn,
) -> None:
    ground = height(x)
    gap = y_bottom - ground
    if gap > 3.0:
        return
    fade = max(0.0, 1.0 - gap / 3.0)
    w = max(4, round(camera.scale(half_w * 2 * (1.0 + 0.3 * gap))))
    h = max(3, round(camera.scale(0.16)))
    image = _shadow_ellipse(w // 4 * 4, h)
    cx, cy = camera.world_to_screen(x, ground)
    image.set_alpha(round(255 * fade))
    surface.blit(image, image.get_rect(center=(round(cx), round(cy))))


# ---- links, shared by the design and the runtime vehicle ------------------------------------

_LINK_ORDER = (
    LinkKind.ROPE,
    LinkKind.BUNGEE,
    LinkKind.SPRING,
    LinkKind.PISTON,
    LinkKind.BEAM,
    LinkKind.SKID,
    LinkKind.WING,
)
"""Draw order: cables and shocks behind, plates in front."""
_PISTON_CYLINDER = 0.55
"""Cylinder length as a fraction of the piston's build length."""
_THRUSTER_HALF_M = 0.3
_HINGE_RADIUS_M = 0.17
_GYRO_RADIUS_M = 0.2
_GYRO_AT = 0.28
"""Where a gyro sits along its link (from end ``a``), clear of a thruster at the middle."""


def _gyro_spin() -> float:
    return pygame.time.get_ticks() / 1000 * 9.0


def _balloon_color(balloon_id: int) -> theme.Color:
    return theme.BALLOONS[balloon_id % len(theme.BALLOONS)]


def _balloon_center(anchor: Point, velocity: Point, catalog: Catalog) -> Point:
    """World centre of a balloon over its node, leaning back against the node's motion."""
    spec = catalog.balloon
    lx, ly = -velocity[0] * 0.08, 1.0 - velocity[1] * 0.04
    n = math.hypot(lx, ly) or 1.0
    reach = spec.string_m + spec.radius_m
    return (anchor[0] + lx / n * reach, anchor[1] + max(0.2, ly / n) * reach)


def _paint_balloons(
    surface: pygame.Surface,
    camera: Camera,
    balloons: Sequence[tuple[int, Point, Point]],
    catalog: Catalog,
) -> None:
    """Each balloon given as ``(id, node position, node velocity)`` in world units."""
    for balloon_id, anchor, velocity in balloons:
        center = _balloon_center(anchor, velocity, catalog)
        paint_balloon(
            surface,
            camera.world_to_screen(*anchor),
            camera.world_to_screen(*center),
            camera.scale(catalog.balloon.radius_m),
            _balloon_color(balloon_id),
        )


def _link_width(kind: LinkKind, camera: Camera, catalog: Catalog) -> float:
    match kind:
        case LinkKind.SKID:
            return max(7.0, camera.scale(catalog.skid.thickness * 2.2))
        case LinkKind.WING:
            return max(4.0, camera.scale(catalog.wing.thickness * 2.0))
        case _:
            return max(5.0, camera.scale(catalog.beam.thickness * 2.8))


def _paint_link(
    surface: pygame.Surface,
    kind: LinkKind,
    ends: tuple[Point, Point],
    *,
    width: float,
    zoom: float,
    rest_px: float,
    stress: float = 0.0,
    broken: bool = False,
) -> None:
    a, b = ends
    if broken:
        paint_beam(surface, a, b, width, broken=True)
        return
    match kind:
        case LinkKind.BEAM:
            paint_beam(surface, a, b, width, theme.stress_color(stress))
        case LinkKind.SKID:
            paint_skid(surface, a, b, width, theme.stress_color(stress, theme.SKID))
        case LinkKind.WING:
            paint_wing(surface, a, b, width, theme.stress_color(stress, theme.WING))
        case LinkKind.SPRING:
            paint_spring(surface, a, b, zoom)
        case LinkKind.ROPE:
            paint_rope(surface, a, b, rest_px, zoom)
        case LinkKind.BUNGEE:
            paint_bungee(surface, a, b, rest_px, zoom)
        case LinkKind.PISTON:
            paint_piston(surface, a, b, rest_px * _PISTON_CYLINDER, zoom)


# ---- runtime vehicle -----------------------------------------------------------------------


def draw_vehicle(
    surface: pygame.Surface,
    camera: Camera,
    vehicle: Vehicle,
    height: HeightFn | None = None,
) -> None:
    zoom = _zoom(camera.ppm, 60.0)
    _draw_vehicle_balloons(surface, camera, vehicle)
    if height is not None:
        for wheel in vehicle.wheels.values():
            p = wheel.body.position
            r = wheel.shape.radius
            _draw_contact_shadow(surface, camera, x=p.x, y_bottom=p.y - r, half_w=r, height=height)

    for wheel in vehicle.wheels.values():
        wp = wheel.body.position
        paint_wheel(
            surface,
            camera.world_to_screen(wp.x, wp.y),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
            hub=False,
        )

    for kind in _LINK_ORDER:
        for link in vehicle.links.values():
            if link.kind is not kind:
                continue
            if link.shape is not None and link.body is not None:
                a = link.body.local_to_world(link.shape.a)
                b = link.body.local_to_world(link.shape.b)
            elif link.broken:
                continue  # body-less links simply vanish
            else:
                a = vehicle.nodes[link.node_a].body.position
                b = vehicle.nodes[link.node_b].body.position
            _paint_link(
                surface,
                kind,
                (camera.world_to_screen(*a), camera.world_to_screen(*b)),
                width=_link_width(kind, camera, DEFAULT_CATALOG),
                zoom=zoom,
                rest_px=camera.scale(link.rest_length),
                stress=link.stress,
                broken=link.broken,
            )

    flicker = hash01(pygame.time.get_ticks() // 40, 7)
    for t in vehicle.thrusters.values():
        link = vehicle.links[t.link_id]
        if link.shape is None or link.body is None or link.broken:
            continue
        paint_thruster(
            surface,
            camera.world_to_screen(*link.body.local_to_world(link.shape.a)),
            camera.world_to_screen(*link.body.local_to_world(link.shape.b)),
            max(8.0, camera.scale(_THRUSTER_HALF_M)),
            toward_b=t.direction > 0,
            firing=t.firing,
            flicker=flicker,
        )

    _draw_vehicle_gyros(surface, camera, vehicle)

    wheel_nodes = {w.node_id for w in vehicle.wheels.values() if not w.detached}
    for wheel in vehicle.wheels.values():
        wp = wheel.body.position
        paint_hub(
            surface,
            camera.world_to_screen(wp.x, wp.y),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
        )

    hinge_nodes = {h.node_id for h in vehicle.hinges.values() if h.active}
    for h in vehicle.hinges.values():
        if not h.active:
            continue
        p = vehicle.nodes[h.node_id].body.position
        paint_hinge(
            surface,
            camera.world_to_screen(p.x, p.y),
            camera.scale(_HINGE_RADIUS_M),
            clockwise=h.swing < 0,
            on=vehicle.actuators_on,
        )

    for node in vehicle.nodes.values():
        if node.node_id in wheel_nodes | hinge_nodes and not node.is_core and not node.ballast:
            continue
        p = node.body.position
        center = camera.world_to_screen(p.x, p.y)
        radius = camera.scale(node.shape.radius)
        if node.is_core:
            paint_core(surface, center, radius, node.body.angle)
        elif node.ballast:
            paint_ballast(surface, center, radius, node.ballast, node.body.angle)
        else:
            paint_node(surface, center, radius)


def _draw_vehicle_balloons(surface: pygame.Surface, camera: Camera, vehicle: Vehicle) -> None:
    balloons: list[tuple[int, Point, Point]] = []
    for balloon in vehicle.balloons.values():
        body = vehicle.nodes[balloon.node_id].body
        p, v = body.position, body.velocity
        balloons.append((balloon.balloon_id, (p.x, p.y), (v.x, v.y)))
    _paint_balloons(surface, camera, balloons, DEFAULT_CATALOG)


def _draw_vehicle_gyros(surface: pygame.Surface, camera: Camera, vehicle: Vehicle) -> None:
    spin = _gyro_spin()
    for g in vehicle.gyros.values():
        link = vehicle.links[g.link_id]
        if not g.active or link.shape is None or link.body is None:
            continue
        a, b = link.shape.a, link.shape.b
        local = (a.x + (b.x - a.x) * _GYRO_AT, a.y + (b.y - a.y) * _GYRO_AT)
        paint_gyro(
            surface,
            camera.world_to_screen(*link.body.local_to_world(local)),
            camera.scale(_GYRO_RADIUS_M),
            spin,
            g.effort,
        )


# ---- editable design ------------------------------------------------------------------------


def draw_design(
    surface: pygame.Surface,
    camera: Camera,
    design: VehicleDesign,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    bad_nodes: Collection[int] = (),
    bad_links: Collection[int] = (),
    hover_node: int | None = None,
    selected_node: int | None = None,
) -> None:
    zoom = _zoom(camera.ppm, 60.0)
    balloons: list[tuple[int, Point, Point]] = []
    for balloon in design.balloons:
        n = design.node(balloon.node)
        balloons.append((balloon.id, (n.x, n.y), (0.0, 0.0)))
    _paint_balloons(surface, camera, balloons, catalog)
    for wheel in design.wheels:
        n = design.node(wheel.node)
        motor = wheel.kind is WheelKind.MOTOR
        radius = wheel_radius(wheel, catalog)
        paint_wheel(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=motor,
            hub=False,
        )

    for kind in _LINK_ORDER:
        width = _link_width(kind, camera, catalog)
        for link in design.links:
            if link.kind is not kind:
                continue
            a, b = design.node(link.a), design.node(link.b)
            pa, pb = camera.world_to_screen(a.x, a.y), camera.world_to_screen(b.x, b.y)
            if link.id in bad_links:
                prims.line(surface, pa, pb, width + 8, (*theme.ERROR, 120))
            _paint_link(
                surface,
                kind,
                (pa, pb),
                width=width,
                zoom=zoom,
                rest_px=camera.scale(design.link_length(link)),
            )

    for t in design.thrusters:
        link = design.link(t.link)
        a, b = design.node(link.a), design.node(link.b)
        paint_thruster(
            surface,
            camera.world_to_screen(a.x, a.y),
            camera.world_to_screen(b.x, b.y),
            max(8.0, camera.scale(_THRUSTER_HALF_M)),
            toward_b=t.toward == link.b,
        )

    for g in design.gyros:
        link = design.link(g.link)
        a, b = design.node(link.a), design.node(link.b)
        paint_gyro(
            surface,
            camera.world_to_screen(a.x + (b.x - a.x) * _GYRO_AT, a.y + (b.y - a.y) * _GYRO_AT),
            camera.scale(_GYRO_RADIUS_M),
            0.6,
        )

    for wheel in design.wheels:
        n = design.node(wheel.node)
        paint_hub(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(wheel_radius(wheel, catalog)),
            math.pi / 2,
            driven=wheel.kind is WheelKind.MOTOR,
        )

    for n in design.nodes:
        radius = catalog.core.radius if n.is_core else catalog.node.radius + 0.03 * n.ballast
        center = camera.world_to_screen(n.x, n.y)
        r_px = camera.scale(radius)
        if n.is_core:
            paint_core(surface, center, r_px, 0.0)
        elif n.ballast:
            paint_ballast(surface, center, r_px, n.ballast)
        elif (hinge := design.hinge_at(n.id)) is not None:
            paint_hinge(
                surface, center, camera.scale(_HINGE_RADIUS_M), clockwise=hinge.swing_deg < 0
            )
        elif design.wheel_on(n.id) is None:
            paint_node(surface, center, r_px)
        highlight: theme.Color | None = None
        if n.id in bad_nodes:
            highlight = theme.ERROR
        elif n.id == selected_node:
            highlight = theme.ACCENT
        elif n.id == hover_node:
            highlight = theme.HIGHLIGHT
        if highlight is not None:
            ring_r = max(r_px, 5) + 5
            prims.circle(surface, center, ring_r + 2, (*highlight, 60))
            prims.ring(surface, center, ring_r, highlight)
            prims.ring(surface, center, ring_r + 1, highlight)
