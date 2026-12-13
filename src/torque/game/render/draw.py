"""Flat-vector drawing of terrain, runtime vehicles and editable designs.

Part painters (``paint_*``) work in screen pixels and are shared by the Run scene, the
Build scene and the toolbar icons, so a part looks the same everywhere.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Sequence
from functools import lru_cache

import pygame

from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.game.render import prims
from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.ui import theme
from torque.game.ui.widgets import draw_pill, draw_text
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


# ---- runtime vehicle -----------------------------------------------------------------------


def draw_vehicle(
    surface: pygame.Surface,
    camera: Camera,
    vehicle: Vehicle,
    height: HeightFn | None = None,
) -> None:
    zoom = _zoom(camera.ppm, 60.0)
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

    beam_w = max(5.0, camera.scale(DEFAULT_CATALOG.beam.thickness * 2.8))
    for link in vehicle.links.values():
        if link.shape is None and not link.broken:
            pa = vehicle.nodes[link.node_a].body.position
            pb = vehicle.nodes[link.node_b].body.position
            paint_spring(surface, camera.world_to_screen(*pa), camera.world_to_screen(*pb), zoom)
    for link in vehicle.links.values():
        if link.shape is not None and link.body is not None:
            a = camera.world_to_screen(*link.body.local_to_world(link.shape.a))
            b = camera.world_to_screen(*link.body.local_to_world(link.shape.b))
            paint_beam(surface, a, b, beam_w, theme.stress_color(link.stress), broken=link.broken)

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

    for node in vehicle.nodes.values():
        if node.node_id in wheel_nodes and not node.is_core and not node.ballast:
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
    for wheel in design.wheels:
        n = design.node(wheel.node)
        motor = wheel.kind is WheelKind.MOTOR
        radius = catalog.motor_wheel.radius if motor else catalog.wheel.radius
        paint_wheel(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=motor,
            hub=False,
        )

    beam_w = max(5.0, camera.scale(catalog.beam.thickness * 2.8))
    for kind in (LinkKind.SPRING, LinkKind.BEAM):
        for link in design.links:
            if link.kind is not kind:
                continue
            a, b = design.node(link.a), design.node(link.b)
            pa, pb = camera.world_to_screen(a.x, a.y), camera.world_to_screen(b.x, b.y)
            if link.id in bad_links:
                prims.line(surface, pa, pb, beam_w + 8, (*theme.ERROR, 120))
            if kind is LinkKind.BEAM:
                paint_beam(surface, pa, pb, beam_w)
            else:
                paint_spring(surface, pa, pb, zoom)

    wheel_kinds = {w.node: w.kind for w in design.wheels}
    for node_id, wheel_kind in wheel_kinds.items():
        n = design.node(node_id)
        radius = (
            catalog.motor_wheel.radius if wheel_kind is WheelKind.MOTOR else catalog.wheel.radius
        )
        paint_hub(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=wheel_kind is WheelKind.MOTOR,
        )

    for n in design.nodes:
        radius = catalog.core.radius if n.is_core else catalog.node.radius + 0.03 * n.ballast
        center = camera.world_to_screen(n.x, n.y)
        r_px = camera.scale(radius)
        if n.is_core:
            paint_core(surface, center, r_px, 0.0)
        elif n.ballast:
            paint_ballast(surface, center, r_px, n.ballast)
        elif n.id not in wheel_kinds:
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
