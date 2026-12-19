"""Flat-vector drawing of terrain, runtime vehicles and editable designs.

Part painters (``paint_*``) work in screen pixels and are shared by the Run scene, the
Build scene and the toolbar icons, so a part looks the same everywhere.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Collection, Sequence
from functools import lru_cache

import pygame

from torque.domain.design import LinkKind, VehicleDesign, WheelKind, wheel_radius
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.game.render import prims, textures
from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import AnyColor, Canvas
from torque.game.ui import theme
from torque.game.ui.widgets import draw_pill, draw_text
from torque.physics.factory import VehicleFactory
from torque.physics.pickups import FuelBoxes
from torque.physics.terrain import FeatureKind, TerrainStream, ZoneKind
from torque.physics.terrain.caves import Cave
from torque.physics.vehicle import Vehicle, WheelPart

Point = tuple[float, float]
Squash = tuple[Point, float]
"""Screen direction toward the ground contact and how far a tyre gives there, px."""
HeightFn = Callable[[float], float]

_GRASS_M = 0.22
_DECOR_CELL_M = 0.9

_SOIL_TILE_M = 6.0
_CAP_TILE_M = 2.5
_ROCK_TILE_M = 4.0
"""World size of one repeat of the soil, surface and rock detail textures."""


def _textured(
    canvas: Canvas,
    camera: Camera,
    points: Sequence[Point],
    texture: pygame.Surface,
    color: AnyColor,
    *,
    tile_m: float,
) -> None:
    """``points`` filled with ``color`` and world-fixed ``texture`` detail."""
    canvas.pattern(
        points, texture, color, origin=camera.world_to_screen(0.0, 0.0), tile=camera.scale(tile_m)
    )


# ---- ground ---------------------------------------------------------------------------------


_PALETTES: dict[ZoneKind, theme.GroundPalette] = {
    ZoneKind.MEADOW: theme.MEADOW_GROUND,
    ZoneKind.HILLS: theme.HILLS_GROUND,
    ZoneKind.ROCKS: theme.ROCKS_GROUND,
    ZoneKind.BADLANDS: theme.BADLANDS_GROUND,
    ZoneKind.CANYON: theme.CANYON_GROUND,
    ZoneKind.JUMPS: theme.JUMPS_GROUND,
    ZoneKind.CAVE: theme.CAVE_GROUND,
    ZoneKind.RIVER: theme.RIVER_GROUND,
    ZoneKind.ICE: theme.ICE_GROUND,
    ZoneKind.BOG: theme.BOG_GROUND,
    ZoneKind.GAUNTLET: theme.ROCKS_GROUND,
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
        flowers=pa.flowers if t < 0.5 else pb.flowers,
        shrubs=pa.shrubs if t < 0.5 else pb.shrubs,
        stones=pa.stones if t < 0.5 else pb.stones,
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


def dust_color(terrain: TerrainStream, x: float) -> theme.Color:
    """Colour of the dust the wheels raise at ``x``: the zone's topsoil, sun-bleached."""
    return theme.lerp_color(_palette_at(terrain, x).top, theme.DUST_LIGHT, 0.45)


def draw_terrain(canvas: Canvas, camera: Camera, terrain: TerrainStream) -> None:
    """Visible ground: far canyon wall, zone-coloured strata and cap, then the rocks."""
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    points = [p for chunk in terrain.chunks for p in chunk.points if x0 <= p[0] <= x1]
    if len(points) < 2:
        return
    gen = terrain.generator
    rocks = [_rock_height(terrain, x) for x, _ in points]
    ground = [(x, y - r) for (x, y), r in zip(points, rocks, strict=True)]
    hills = [gen.hill_height(x) for x, _ in points]
    _draw_far_wall(canvas, camera, ground, hills, _palette_at(terrain, points[0][0]))

    start = 0
    palette = _palette_at(terrain, points[0][0])
    for i in range(1, len(points)):
        here = _palette_at(terrain, (points[i - 1][0] + points[i][0]) / 2)
        if here is not palette:
            draw_ground(canvas, camera, ground[start:i], gen.height, palette, base=hills[start:i])
            start, palette = i - 1, here
    draw_ground(canvas, camera, ground[start:], gen.height, palette, base=hills[start:])
    _draw_rocks(canvas, camera, terrain, x0, x1)


# ---- caves ----------------------------------------------------------------------------------


def _roof_lines(camera: Camera, terrain: TerrainStream) -> list[tuple[Cave, list[Point]]]:
    """Every cave roof in view, sampled like the physics roof (world metres)."""
    gen = terrain.generator
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    step = gen.config.segment_length_m
    out: list[tuple[Cave, list[Point]]] = []
    for cave in gen.caves_between(x0, x1):
        lo, hi = max(x0, cave.start), min(x1, cave.end)
        if hi <= lo:
            continue
        xs = {lo, hi, *cave.knot_xs(lo, hi)}
        xs.update(k * step for k in range(math.ceil(lo / step), math.floor(hi / step) + 1))
        line = [(x, y) for x in sorted(xs) if (y := gen.roof(x)) is not None]
        if len(line) >= 2:
            out.append((cave, line))
    return out


def draw_cave_backs(canvas: Canvas, camera: Camera, terrain: TerrainStream) -> None:
    """The dark far wall of each cave in view, from its roof down behind the floor."""
    gen = terrain.generator
    for cave, line in _roof_lines(camera, terrain):
        floor = [(x, gen.height(x) - 3.0) for x, _ in reversed(line)]
        wall = [camera.world_to_screen(x, y) for x, y in (*line, *floor)]
        _textured(canvas, camera, wall, textures.rock(), theme.CAVE_WALL, tile_m=_ROCK_TILE_M)
        # daylight reaches a little way in at the mouth and the exit
        for x, side in ((cave.start, 1.0), (cave.end, -1.0)):
            if not line[0][0] <= x <= line[-1][0]:
                continue
            for k in range(4):
                far = x + side * (1.5 + k * 1.5)
                roof_x, roof_far = gen.roof(x), gen.roof(far)
                if roof_x is None or roof_far is None:
                    continue
                band = [
                    camera.world_to_screen(x, gen.height(x) - 0.5),
                    camera.world_to_screen(far, gen.height(far) - 0.5),
                    camera.world_to_screen(far, roof_far),
                    camera.world_to_screen(x, roof_x),
                ]
                canvas.polygon(band, (*theme.CAVE_ROCK, 26))


def draw_cave_roofs(canvas: Canvas, camera: Camera, terrain: TerrainStream) -> None:
    """The rock over each cave in view: its jagged roof and the cliffs over mouth and exit."""
    top = camera.screen_to_world(0.0, -20.0)[1]
    for cave, line in _roof_lines(camera, terrain):
        sky = max(top, max(y for _, y in line) + 1.0)
        mass = [(line[-1][0], sky), (line[0][0], sky), *line]
        points = [camera.world_to_screen(x, y) for x, y in mass]
        stone = textures.rock()
        _textured(canvas, camera, points, stone, theme.CAVE_ROCK, tile_m=_ROCK_TILE_M)
        # a shadowed band along the underside, and a lit rim on the cliffs
        under = [camera.world_to_screen(x, y) for x, y in line]
        lip = [camera.world_to_screen(x, y + 0.35) for x, y in reversed(line)]
        canvas.polygon([*under, *lip], (*theme.shade(theme.CAVE_ROCK, 0.55), 255))
        canvas.polyline(under, max(1.5, camera.scale(0.04)), theme.shade(theme.CAVE_ROCK, 0.4))
        for x, y in (line[0], line[-1]):
            if x in (cave.start, cave.end):
                face = camera.world_to_screen(x, y), camera.world_to_screen(x, sky)
                canvas.line(*face, max(2.0, camera.scale(0.07)), theme.shade(theme.CAVE_ROCK, 1.2))


def _rock_height(terrain: TerrainStream, x: float) -> float:
    feature = terrain.generator.feature_at(x)
    if feature is None or feature.kind is not FeatureKind.ROCKS:
        return 0.0
    return terrain.generator.feature_height(x)


def _draw_far_wall(
    canvas: Canvas,
    camera: Camera,
    ground: Sequence[Point],
    hills: Sequence[float],
    palette: theme.GroundPalette,
) -> None:
    """Back wall seen through ditches and gaps (where the ground dips below the hills)."""
    if all(y >= h - 0.05 for (_, y), h in zip(ground, hills, strict=True)):
        return
    bottom = canvas.get_height() + 10
    line = [camera.world_to_screen(x, max(y, h)) for (x, y), h in zip(ground, hills, strict=True)]
    color = theme.shade(theme.lerp_color(palette.mid, palette.deep, 0.5), 0.72)
    wall = [(line[0][0], bottom), *line, (line[-1][0], bottom)]
    _textured(canvas, camera, wall, textures.soil(), color, tile_m=_SOIL_TILE_M)


def draw_ground(
    canvas: Canvas,
    camera: Camera,
    points: Sequence[Point],
    height: HeightFn,
    palette: theme.GroundPalette = theme.MEADOW_GROUND,
    *,
    base: Sequence[float] | None = None,
) -> None:
    """Capped, layered soil below the polyline ``points`` (world metres).

    ``base`` gives the smooth hill height at each point; the deeper strata follow it rather
    than the canvas, so features cut through the layers like exposed rock.
    """
    if len(points) < 2:
        return
    bottom = canvas.get_height() + 10
    hills = base if base is not None else [y for _, y in points]
    layers = [(palette.top, [camera.world_to_screen(x, y) for x, y in points])]
    for depth, color in zip(_STRATA_DEPTHS, (palette.mid, palette.deep), strict=True):
        line = [
            camera.world_to_screen(x, min(y - 0.25, h - depth))
            for (x, y), h in zip(points, hills, strict=True)
        ]
        layers.append((color, line))
    seam = max(1.5, camera.scale(0.035))
    for k, (color, line) in enumerate(layers):
        if min(p[1] for p in line) > bottom:
            continue
        layer = [(line[0][0], bottom), *line, (line[-1][0], bottom)]
        _textured(canvas, camera, layer, textures.soil(), color, tile_m=_SOIL_TILE_M)
        if k:  # a lighter sediment seam along the top of each deeper stratum
            canvas.polyline(line, seam, theme.shade(color, 1.1))

    _draw_soil_detail(
        canvas, camera, x0=points[0][0], x1=points[-1][0], height=height, palette=palette
    )

    grassy = palette.tufts or palette.flowers
    top = [camera.world_to_screen(x, y) for x, y in points]
    under = [camera.world_to_screen(x, y - d) for x, y, d in _cap_edge(points, grassy)]
    # soft shadow the cap casts on the soil just below it
    drop = max(3.0, camera.scale(0.16))
    shade = [(x, y + drop) for x, y in under]
    canvas.polygon([*under, *reversed(shade)], (*theme.shade(palette.top, 0.5), 60))
    surface = textures.grass() if grassy else textures.grit()
    cap = [*top, *reversed(under)]
    _textured(canvas, camera, cap, surface, palette.cap_dark, tile_m=_CAP_TILE_M)
    inner = [camera.world_to_screen(x, y - d * 0.78) for x, y, d in _cap_edge(points, grassy)]
    _textured(canvas, camera, [*top, *reversed(inner)], surface, palette.cap, tile_m=_CAP_TILE_M)
    canvas.polyline(top, max(2.0, camera.scale(0.05)), palette.cap_light)
    x0, x1 = points[0][0], points[-1][0]
    if palette.stones:
        _draw_surface_stones(canvas, camera, x0=x0, x1=x1, height=height, palette=palette)
    if palette.shrubs:
        _draw_shrubs(canvas, camera, x0=x0, x1=x1, height=height)
    if palette.tufts:
        _draw_tufts(canvas, camera, x0=x0, x1=x1, height=height, palette=palette)
    if palette.flowers:
        _draw_flowers(canvas, camera, x0=x0, x1=x1, height=height, palette=palette)


_SCALLOP_M = 0.42
"""Width of the rounded lobes hanging under a grass cap."""


def _cap_edge(points: Sequence[Point], grassy: bool) -> list[tuple[float, float, float]]:
    """The cap's lower edge as ``(x, y, depth)``: lobed under grass, gently wavy otherwise."""
    lobe = 0.55 if grassy else 0.18
    out: list[tuple[float, float, float]] = []
    for (xa, ya), (xb, yb) in itertools.pairwise(points):
        n = max(1, math.ceil(abs(xb - xa) / (_SCALLOP_M / 3)))
        for i in range(n):
            t = i / n
            x = xa + (xb - xa) * t
            cell = math.floor(x / _SCALLOP_M)
            phase = abs(math.sin(math.pi * x / _SCALLOP_M)) ** 0.7
            depth = _GRASS_M * (1 + lobe * phase * (0.6 + 0.4 * hash01(cell, 41)))
            out.append((x, ya + (yb - ya) * t, depth))
    x, y = points[-1]
    out.append((x, y, _GRASS_M))
    return out


def _draw_rocks(
    canvas: Canvas, camera: Camera, terrain: TerrainStream, x0: float, x1: float
) -> None:
    gen = terrain.generator
    if gen.config.amplitude_scale == 0.0:
        return
    for zone in gen.plan.zones_between(max(x0, gen.config.start_pad_m), x1):
        for feature in zone.features:
            if feature.kind is not FeatureKind.ROCKS or feature.end < x0 or feature.start > x1:
                continue
            for k, rock in enumerate(_split_rocks(feature.knots)):
                _draw_rock(canvas, camera, gen.hill_height, rock, k)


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


_LIGHT = (0.55, 0.83)
"""Direction toward the sun (x right, y up), shared by everything lit in the world."""


def _draw_rock(
    canvas: Canvas,
    camera: Camera,
    hill: HeightFn,
    knots: Sequence[tuple[float, float]],
    salt: int,
) -> None:
    """A low-poly boulder: every top edge is a facet lit by how much it faces the sun."""
    top = [camera.world_to_screen(x, hill(x) + h) for x, h in knots]
    left, right = knots[0][0], knots[-1][0]
    base_l = camera.world_to_screen(left, hill(left))
    base_r = camera.world_to_screen(right, hill(right))
    color = theme.shade(theme.ROCK, 0.85 + 0.25 * hash01(round(left * 100), salt))
    stone = textures.rock()
    _textured(
        canvas, camera, [*top, base_r, base_l], stone, theme.shade(color, 0.6), tile_m=_ROCK_TILE_M
    )
    peak = min(top, key=lambda p: p[1])
    core = (
        (base_l[0] + base_r[0]) / 2 * 0.6 + peak[0] * 0.4,
        (base_l[1] + base_r[1]) / 2 * 0.55 + peak[1] * 0.45,
    )
    for a, b in itertools.pairwise(top):
        dx, dy = b[0] - a[0], -(b[1] - a[1])
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length  # outward normal of a left-to-right outline
        light = max(0.0, nx * _LIGHT[0] + ny * _LIGHT[1])
        facet = theme.shade(color, 0.66 + 0.62 * light)
        _textured(canvas, camera, [a, b, core], stone, facet, tile_m=_ROCK_TILE_M)
    lower = [base_l, core, base_r]
    _textured(canvas, camera, lower, stone, theme.shade(color, 0.62), tile_m=_ROCK_TILE_M)
    canvas.polyline(top, max(1.0, camera.scale(0.015)), theme.shade(color, 0.66))


def _cells(x0: float, x1: float) -> range:
    return range(math.floor(x0 / _DECOR_CELL_M), math.ceil(x1 / _DECOR_CELL_M))


def _draw_soil_detail(
    canvas: Canvas,
    camera: Camera,
    *,
    x0: float,
    x1: float,
    height: HeightFn,
    palette: theme.GroundPalette,
) -> None:
    """Buried pebbles with a lit top and short sediment streaks, at hashed spots."""
    h_max = canvas.get_height()
    for i in _cells(x0, x1):
        r = hash01(i, 11)
        x = (i + hash01(i, 12)) * _DECOR_CELL_M
        depth = 0.45 + 2.2 * hash01(i, 13)
        cx, cy = camera.world_to_screen(x, height(x) - depth)
        if cy > h_max + 20:
            continue
        layer = palette.top if depth < 0.75 else palette.mid if depth < 2.3 else palette.deep
        if r < 0.4:
            size = camera.scale(0.05 + 0.08 * hash01(i, 14))
            rect = pygame.FRect(0, 0, max(2.0, size * 2.2), max(2.0, size * 1.4))
            rect.center = (cx, cy)
            color = theme.lerp_color(palette.pebble, layer, 0.25 * (depth > 1.5))
            canvas.ellipse(rect.move(0, 2), theme.shade(layer, 0.72))
            canvas.ellipse(rect, color)
            shine = rect.inflate(-rect.width / 2, -rect.height / 2).move(
                rect.width / 8, -rect.height / 6
            )
            if shine.width >= 2:
                canvas.ellipse(shine, theme.shade(color, 1.18))
        elif r < 0.75:
            length = camera.scale(0.3 + 0.5 * hash01(i, 16))
            canvas.line(
                (cx - length / 2, cy),
                (cx + length / 2, cy),
                max(1.5, camera.scale(0.025)),
                theme.shade(layer, 0.9 if hash01(i, 17) < 0.6 else 1.07),
            )


def _draw_surface_stones(
    canvas: Canvas,
    camera: Camera,
    *,
    x0: float,
    x1: float,
    height: HeightFn,
    palette: theme.GroundPalette,
) -> None:
    if camera.scale(0.1) < 2:
        return
    for i in _cells(x0, x1):
        if hash01(i, 51) > 0.35:
            continue
        x = (i + hash01(i, 52)) * _DECOR_CELL_M
        bx, by = camera.world_to_screen(x, height(x))
        w = camera.scale(0.12 + 0.14 * hash01(i, 53))
        h = w * 0.6
        rect = pygame.FRect(0, 0, max(3.0, w * 2), max(2.0, h * 2))
        rect.midbottom = (bx, by + h * 0.6)
        color = theme.shade(palette.pebble, 0.85 + 0.2 * hash01(i, 54))
        canvas.ellipse(rect, theme.shade(color, 0.7))
        canvas.ellipse(rect.inflate(-2, -2).move(1, -1), color)


def _draw_shrubs(canvas: Canvas, camera: Camera, *, x0: float, x1: float, height: HeightFn) -> None:
    """Dry desert scrub: a dome of twigs."""
    size = camera.scale(0.22)
    if size < 3:
        return
    for i in _cells(x0, x1):
        if hash01(i, 61) > 0.22:
            continue
        x = (i + hash01(i, 62)) * _DECOR_CELL_M
        bx, by = camera.world_to_screen(x, height(x))
        s = size * (0.7 + 0.6 * hash01(i, 63))
        for k in range(7):
            a = math.pi * (0.12 + 0.76 * k / 6)
            tip = (bx + math.cos(a) * s * 1.3, by - math.sin(a) * s)
            color = theme.SHRUB if k % 2 else theme.SHRUB_DARK
            canvas.line((bx, by + 1), tip, max(1.2, s * 0.1), color)
            canvas.circle(tip, max(1.0, s * 0.12), color)


def _wind(x: float) -> float:
    """Sideways sway of plants at ``x`` now: slow gusts rolling along the ground."""
    t = pygame.time.get_ticks() / 1000
    return 0.16 * math.sin(t * 1.5 - x * 0.32) + 0.07 * math.sin(t * 3.1 - x * 1.4)


def _draw_flowers(
    canvas: Canvas,
    camera: Camera,
    *,
    x0: float,
    x1: float,
    height: HeightFn,
    palette: theme.GroundPalette,
) -> None:
    size = camera.scale(0.05)
    if size < 1.5:
        return
    for i in _cells(x0, x1):
        if hash01(i, 71) > 0.3:
            continue
        x = (i + hash01(i, 72)) * _DECOR_CELL_M
        bx, by = camera.world_to_screen(x, height(x))
        stem = camera.scale(0.16 + 0.12 * hash01(i, 73))
        lean = ((hash01(i, 74) - 0.5) * 0.5 + _wind(x)) * stem
        head = (bx + lean, by - stem)
        canvas.line((bx, by + 1), head, max(1.2, size * 0.4), palette.cap_dark)
        color = theme.FLOWERS[int(hash01(i, 75) * len(theme.FLOWERS))]
        for k in range(5):
            a = k * math.tau / 5 + hash01(i, 76)
            canvas.circle(
                (head[0] + math.cos(a) * size, head[1] + math.sin(a) * size),
                size * 0.75,
                color,
            )
        canvas.circle(head, size * 0.6, (250, 196, 60))


def _draw_tufts(
    canvas: Canvas,
    camera: Camera,
    *,
    x0: float,
    x1: float,
    height: HeightFn,
    palette: theme.GroundPalette,
) -> None:
    blade = camera.scale(0.18)
    if blade < 3:
        return
    for i in _cells(x0, x1):
        if hash01(i, 21) > 0.6:
            continue
        x = (i + hash01(i, 22)) * _DECOR_CELL_M
        bx, by = camera.world_to_screen(x, height(x))
        h = blade * (0.7 + 0.6 * hash01(i, 23))
        half = max(1.5, blade * 0.09)
        wind = _wind(x) * 1.6
        for k, lean in enumerate((-0.7, -0.3, 0.05, 0.35, 0.75)):
            tall = h * (1.0 - abs(lean) * 0.45)
            color = (palette.cap_dark, palette.cap, palette.cap_light)[(k + i) % 3]
            root = bx + (k - 2) * half * 1.2
            sway = wind * (0.8 + 0.4 * k / 4)  # the tip bends most
            mid = (root + (lean + sway * 0.4) * tall * 0.35, by - tall * 0.55)
            tip = (root + (lean + sway) * tall, by - tall * (1.0 - 0.08 * sway * sway))
            canvas.polygon(
                [(root - half, by + 2), mid, tip, (mid[0] + 0.5, mid[1]), (root + half, by + 2)],
                color,
            )


def draw_distance_markers(
    canvas: Canvas,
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
            canvas.line(a, b, max(2.0, camera.scale(0.05)), theme.shade(theme.MARKER, 1.4))
            continue
        top = _flag_post(canvas, camera, x, ground, theme.FLAG if d else theme.TEXT)
        label = "START" if d == 0 else f"{d} m"
        draw_pill(canvas, fonts.label, label, (top[0], top[1] - 18), theme.PANEL, alpha=200)

    if best_m is not None and best_m > 1.0:
        x = start_x + best_m
        if x0 <= x <= x1:
            top = _flag_post(canvas, camera, x, terrain.generator.height(x), theme.ACCENT)
            draw_pill(
                canvas,
                fonts.label,
                f"BEST {best_m:.0f} m",
                (top[0], top[1] - 18),
                theme.ACCENT,
                text_color=theme.PANEL,
            )


def draw_zone_signs(
    canvas: Canvas, camera: Camera, terrain: TerrainStream, fonts: theme.Fonts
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
        canvas.line(base, top, post_w, theme.MARKER)
        title = zone.display_name.upper()
        level = "REST" if zone.level == 0 else f"LV {zone.level}"
        title_w, title_h = fonts.label.size(title)
        level_w, _ = fonts.label.size(level)
        board = pygame.FRect(0, 0, title_w + level_w + 38, title_h + 14)
        board.midbottom = (top[0], top[1] + 4)
        palette = ground_palette(zone.kind)
        canvas.drop_shadow(board, 6, blur=6, offset=(0, 3), alpha=80)
        canvas.rounded_rect(
            board, (*theme.PANEL, 235), 6, border=(*palette.cap, 255), border_width=2
        )
        draw_text(
            canvas, fonts.label, title, (board.x + 12, board.centery), theme.TEXT, anchor="midleft"
        )
        draw_text(
            canvas,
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


def draw_fuel_boxes(canvas: Canvas, camera: Camera, fuel: FuelBoxes) -> None:
    """Fuel boxes in view: a battery crate with a bolt, or a faint outline once taken."""
    x0, x1 = camera.visible_x_range(margin_m=1.0)
    for box in fuel.between(x0, x1):
        cx, base_y = camera.world_to_screen(box.x, box.y)
        w, h = camera.scale(_BOX_W_M), camera.scale(_BOX_H_M)
        body = pygame.FRect(0, 0, max(6.0, w), max(5.0, h))
        body.midbottom = (cx, base_y + 1)
        if box.collected:
            corners = [body.topleft, body.topright, body.bottomright, body.bottomleft]
            canvas.polygon(corners, (*theme.TEXT, 40))
            continue
        canvas.glow(body.center, round(w * 1.1), theme.OK, 70)
        cap = pygame.FRect(0, 0, max(3.0, w * 0.3), max(2.0, h * 0.14))
        cap.midbottom = (body.centerx, body.top + 1)
        radius = max(2, round(h * 0.16))
        canvas.rounded_rect(cap, (*theme.MARKER, 255), max(1, radius // 2))
        canvas.rounded_rect(
            body, (*theme.OK, 255), radius, border=(*theme.MARKER, 255), border_width=2
        )
        half_w, half_h = body.width / 2, body.height / 2
        bolt = [(body.centerx + bx * half_w, body.centery + by * half_h) for bx, by in _BOLT]
        canvas.polygon(bolt, theme.PANEL)


def _flag_post(
    canvas: Canvas, camera: Camera, x: float, ground: float, color: theme.Color
) -> Point:
    base = camera.world_to_screen(x, ground - 0.05)
    top = camera.world_to_screen(x, ground + 1.7)
    canvas.line(base, top, max(2.0, camera.scale(0.06)), theme.MARKER)
    flag_w, flag_h = camera.scale(0.7), camera.scale(0.42)
    t = pygame.time.get_ticks() / 1000 * 5 + x
    steps = 8
    upper, lower = [], []
    for i in range(steps + 1):
        f = i / steps
        wave = math.sin(t - f * 4) * flag_h * 0.12 * f
        upper.append((top[0] + flag_w * f, top[1] + wave + flag_h * 0.06 * f))
        lower.append((top[0] + flag_w * f, top[1] + flag_h * (1 - 0.12 * f) + wave))
    canvas.polygon([*upper, *reversed(lower)], color)
    fold = [p for i, p in enumerate(upper) if i % 4 == 2]
    for p in fold:
        canvas.line(
            p,
            (p[0], p[1] + flag_h * 0.85),
            max(1.0, flag_w * 0.06),
            (*theme.shade(color, 0.8), 120),
            round_caps=False,
        )
    canvas.circle(top, max(2.0, camera.scale(0.05)), theme.shade(theme.MARKER, 1.6))
    return top


# ---- part painters (screen space) ----------------------------------------------------------


def _zoom(radius_px: float, reference: float) -> float:
    return max(0.5, min(2.5, radius_px / reference))


def paint_beam(
    canvas: Canvas,
    a: Point,
    b: Point,
    width: float,
    fill: theme.Color = theme.BEAM,
    *,
    broken: bool = False,
) -> None:
    if broken:
        canvas.line(a, b, max(2.0, width * 0.6), theme.BEAM_BROKEN)
        return
    canvas.line(a, b, width, theme.BEAM_EDGE)
    inner = width - max(2.0, width * 0.3)
    canvas.line(a, b, inner, fill)
    if inner >= 4:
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
    canvas.shade_tube(a, b, width, gloss=0.8, strength=0.75)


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


def _axle_position(vehicle: Vehicle, wheel: WheelPart) -> Point:
    """Where a wheel is drawn: fixed on its node while attached. The physics lets the tyre
    give between them; that shows only as the tyre flattening on the ground."""
    body = wheel.body if wheel.detached else vehicle.nodes[wheel.node_id].body
    return (body.position.x, body.position.y)


def _tyre_squash(camera: Camera, vehicle: Vehicle, wheel: WheelPart) -> Squash | None:
    """How far a wheel drawn on its node presses past the ground its tyre rests on, measured
    along the contact normal so the patch lies flat on the ground."""
    if wheel.detached:
        return None
    normals: list[tuple[float, float]] = []
    wheel.body.each_arbiter(lambda arbiter: normals.append(tuple(arbiter.contact_point_set.normal)))
    if not normals:
        return None
    gx = sum(n[0] for n in normals)
    gy = sum(n[1] for n in normals)
    length = math.hypot(gx, gy)
    if length < 1e-9:
        return None
    gx, gy = gx / length, gy / length  # world, from the wheel toward the ground
    node = vehicle.nodes[wheel.node_id].body.position
    offset = node - wheel.body.position
    depth = camera.scale(offset.x * gx + offset.y * gy)
    if depth <= 0.0:
        return None
    return (gx, -gy), depth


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


def _paint_load(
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
    """The driver's helmet: a racing stripe and visor that turn with it, lit from the sun."""
    r = max(5.0, radius_px)
    cx, cy = center
    canvas.circle(
        center,
        r,
        theme.CORE_DARK,
        outline=theme.shade(theme.CORE_DARK, 0.6),
        outline_width=max(2, round(r * 0.12)),
    )
    # sunlit upper right: the shell is lighter away from the shaded lower left
    canvas.circle((cx + r * 0.08, cy - r * 0.08), r * 0.8, theme.CORE)
    canvas.line(
        prims.rotated(center, (-r * 0.15, -r * 0.86), angle),
        prims.rotated(center, (-r * 0.15, r * 0.86), angle),
        max(2.0, r * 0.2),
        theme.ROCKET_NOSE,
        round_caps=False,
    )
    visor_c = prims.rotated(center, (r * 0.38, -r * 0.06), angle)
    canvas.circle(visor_c, r * 0.5, theme.shade(theme.VISOR, 0.6))
    canvas.circle(visor_c, r * 0.42, theme.VISOR)
    if r >= 8:
        glint = [
            prims.rotated(visor_c, (math.cos(t) * r * 0.3, -math.sin(t) * r * 0.3), 0.0)
            for t in (math.radians(d) for d in range(30, 101, 10))
        ]
        canvas.polyline(glint, max(1.5, r * 0.09), theme.VISOR_SHINE)
    canvas.circle(
        (visor_c[0] + r * 0.06, visor_c[1] + r * 0.12),
        max(1.0, r * 0.07),
        (*theme.VISOR_SHINE, 160),
    )
    if r >= 8:
        rim = [
            (cx + math.cos(t) * r * 0.82, cy - math.sin(t) * r * 0.82)
            for t in (math.radians(d) for d in range(35, 80, 9))
        ]
        canvas.polyline(rim, max(1.5, r * 0.08), theme.shade(theme.CORE, 1.35))
    canvas.shade_sphere(center, r, gloss=0.9, strength=0.85)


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
        reach = size * (1.5 + 0.5 * flicker)
        canvas.polygon(
            [at(tail, half_w * 0.75), at(tail - reach, 0.0), at(tail, -half_w * 0.75)],
            theme.FLAME_OUTER,
        )
        canvas.polygon(
            [at(tail, half_w * 0.4), at(tail - reach * 0.6, 0.0), at(tail, -half_w * 0.4)],
            theme.FLAME_INNER,
        )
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


@lru_cache(maxsize=64)
def _shadow_ellipse(width: int, height: int) -> pygame.Surface:
    blur = max(2, height // 2)
    surf = pygame.Surface((width + 4 * blur, height + 4 * blur), pygame.SRCALPHA)
    pygame.draw.ellipse(surf, (10, 16, 24, 110), (2 * blur, 2 * blur, width, height))
    return pygame.transform.gaussian_blur(surf, blur)


def _draw_contact_shadow(
    canvas: Canvas,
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
    canvas.image(image, (cx, cy), anchor="center", alpha=round(255 * fade))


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
    canvas: Canvas,
    camera: Camera,
    balloons: Sequence[tuple[int, Point, Point]],
    catalog: Catalog,
) -> None:
    """Each balloon given as ``(id, node position, node velocity)`` in world units."""
    for balloon_id, anchor, velocity in balloons:
        center = _balloon_center(anchor, velocity, catalog)
        paint_balloon(
            canvas,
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


_FLUTTER_M = 0.07
"""How far a fluttering wing's trailing end swings at its worst, in metres."""
_FLUTTER_HZ = 17.0


def _shaken(ends: tuple[Point, Point], amount_px: float, seed: int) -> tuple[Point, Point]:
    """A fluttering wing: its trailing end buzzes across the span."""
    (ax, ay), (bx, by) = ends
    length = math.hypot(bx - ax, by - ay)
    if length < 1.0:
        return ends
    t = pygame.time.get_ticks() / 1000.0
    swing = amount_px * math.sin(math.tau * _FLUTTER_HZ * t + seed)
    nx, ny = -(by - ay) / length, (bx - ax) / length
    return (ax - nx * swing * 0.3, ay - ny * swing * 0.3), (bx + nx * swing, by + ny * swing)


def _paint_link(
    canvas: Canvas,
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
        paint_beam(canvas, a, b, width, broken=True)
        return
    match kind:
        case LinkKind.BEAM:
            paint_beam(canvas, a, b, width, theme.stress_color(stress))
        case LinkKind.SKID:
            paint_skid(canvas, a, b, width, theme.stress_color(stress, theme.SKID))
        case LinkKind.WING:
            paint_wing(canvas, a, b, width, theme.stress_color(stress, theme.WING))
        case LinkKind.SPRING:
            paint_spring(canvas, a, b, zoom)
        case LinkKind.ROPE:
            paint_rope(canvas, a, b, rest_px, zoom)
        case LinkKind.BUNGEE:
            paint_bungee(canvas, a, b, rest_px, zoom)
        case LinkKind.PISTON:
            paint_piston(canvas, a, b, rest_px * _PISTON_CYLINDER, zoom)


# ---- runtime vehicle -----------------------------------------------------------------------


def draw_vehicle(
    canvas: Canvas,
    camera: Camera,
    vehicle: Vehicle,
    height: HeightFn | None = None,
    *,
    font: pygame.font.Font | None = None,
) -> None:
    """The vehicle as it is now; with ``font``, numbered tags on its rockets when it has
    more than one."""
    zoom = _zoom(camera.ppm, 60.0)
    _draw_vehicle_balloons(canvas, camera, vehicle)
    if height is not None:
        for wheel in vehicle.wheels.values():
            p = wheel.body.position
            r = wheel.shape.radius
            _draw_contact_shadow(canvas, camera, x=p.x, y_bottom=p.y - r, half_w=r, height=height)

    for wheel in vehicle.wheels.values():
        ax, ay = _axle_position(vehicle, wheel)
        paint_wheel(
            canvas,
            camera.world_to_screen(ax, ay),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
            hub=False,
            squash=_tyre_squash(camera, vehicle, wheel),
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
            ends = (camera.world_to_screen(*a), camera.world_to_screen(*b))
            if link.shake > 0.0:
                ends = _shaken(ends, link.shake * camera.scale(_FLUTTER_M), link.link_id)
            _paint_link(
                canvas,
                kind,
                ends,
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
        tag = paint_thruster(
            canvas,
            camera.world_to_screen(*link.body.local_to_world(link.shape.a)),
            camera.world_to_screen(*link.body.local_to_world(link.shape.b)),
            max(8.0, camera.scale(_THRUSTER_HALF_M)),
            toward_b=t.direction > 0,
            firing=t.firing,
            flicker=flicker,
            spent=t.spent,
        )
        if font is not None and len(vehicle.thrusters) > 1:
            paint_rocket_tag(canvas, font, tag, t.number, used=t.lit)

    _draw_vehicle_gyros(canvas, camera, vehicle)

    wheel_nodes = {w.node_id for w in vehicle.wheels.values() if not w.detached}
    for wheel in vehicle.wheels.values():
        ax, ay = _axle_position(vehicle, wheel)
        paint_hub(
            canvas,
            camera.world_to_screen(ax, ay),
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
            canvas,
            camera.world_to_screen(p.x, p.y),
            camera.scale(_HINGE_RADIUS_M),
            clockwise=h.swing < 0,
            on=vehicle.actuators_on,
        )

    for node in vehicle.nodes.values():
        heavy = node.ballast or node.batteries
        if node.node_id in wheel_nodes | hinge_nodes and not node.is_core and not heavy:
            continue
        p = node.body.position
        center = camera.world_to_screen(p.x, p.y)
        radius = camera.scale(node.shape.radius)
        if node.is_core:
            paint_core(canvas, center, radius, node.body.angle)
        elif not _paint_load(
            canvas,
            center,
            radius,
            (node.ballast, node.batteries),
            angle=node.body.angle,
            charge=vehicle.energy_fraction,
        ):
            paint_node(canvas, center, radius)


def _draw_vehicle_balloons(canvas: Canvas, camera: Camera, vehicle: Vehicle) -> None:
    balloons: list[tuple[int, Point, Point]] = []
    for balloon in vehicle.balloons.values():
        body = vehicle.nodes[balloon.node_id].body
        p, v = body.position, body.velocity
        wx, wy = vehicle.air.at(p.y)  # balloons lean with the air flowing past them
        balloons.append((balloon.balloon_id, (p.x, p.y), (v.x - wx, v.y - wy)))
    _paint_balloons(canvas, camera, balloons, DEFAULT_CATALOG)


def _draw_vehicle_gyros(canvas: Canvas, camera: Camera, vehicle: Vehicle) -> None:
    spin = _gyro_spin()
    for g in vehicle.gyros.values():
        link = vehicle.links[g.link_id]
        if not g.active or link.shape is None or link.body is None:
            continue
        a, b = link.shape.a, link.shape.b
        local = (a.x + (b.x - a.x) * _GYRO_AT, a.y + (b.y - a.y) * _GYRO_AT)
        paint_gyro(
            canvas,
            camera.world_to_screen(*link.body.local_to_world(local)),
            camera.scale(_GYRO_RADIUS_M),
            spin,
            g.effort,
        )


# ---- editable design ------------------------------------------------------------------------


def draw_design(
    canvas: Canvas,
    camera: Camera,
    design: VehicleDesign,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    bad_nodes: Collection[int] = (),
    bad_links: Collection[int] = (),
    hover_node: int | None = None,
    selected_node: int | None = None,
    font: pygame.font.Font | None = None,
) -> None:
    zoom = _zoom(camera.ppm, 60.0)
    balloons: list[tuple[int, Point, Point]] = []
    for balloon in design.balloons:
        n = design.node(balloon.node)
        balloons.append((balloon.id, (n.x, n.y), (0.0, 0.0)))
    _paint_balloons(canvas, camera, balloons, catalog)
    for wheel in design.wheels:
        n = design.node(wheel.node)
        motor = wheel.kind is WheelKind.MOTOR
        radius = wheel_radius(wheel, catalog)
        paint_wheel(
            canvas,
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
                canvas.line(pa, pb, width + 8, (*theme.ERROR, 120))
            _paint_link(
                canvas,
                kind,
                (pa, pb),
                width=width,
                zoom=zoom,
                rest_px=camera.scale(design.link_length(link)),
            )

    for number, t in enumerate(design.thrusters, start=1):
        link = design.link(t.link)
        a, b = design.node(link.a), design.node(link.b)
        tag = paint_thruster(
            canvas,
            camera.world_to_screen(a.x, a.y),
            camera.world_to_screen(b.x, b.y),
            max(8.0, camera.scale(_THRUSTER_HALF_M)),
            toward_b=t.toward == link.b,
        )
        if font is not None and len(design.thrusters) > 1:
            paint_rocket_tag(canvas, font, tag, number)

    for g in design.gyros:
        link = design.link(g.link)
        a, b = design.node(link.a), design.node(link.b)
        paint_gyro(
            canvas,
            camera.world_to_screen(a.x + (b.x - a.x) * _GYRO_AT, a.y + (b.y - a.y) * _GYRO_AT),
            camera.scale(_GYRO_RADIUS_M),
            0.6,
        )

    for wheel in design.wheels:
        n = design.node(wheel.node)
        paint_hub(
            canvas,
            camera.world_to_screen(n.x, n.y),
            camera.scale(wheel_radius(wheel, catalog)),
            math.pi / 2,
            driven=wheel.kind is WheelKind.MOTOR,
        )

    for n in design.nodes:
        center = camera.world_to_screen(n.x, n.y)
        r_px = camera.scale(VehicleFactory(catalog).node_radius(n.is_core, n.ballast, n.batteries))
        if n.is_core:
            paint_core(canvas, center, r_px, 0.0)
        elif n.ballast or n.batteries:
            _paint_load(canvas, center, r_px, (n.ballast, n.batteries))
        elif (hinge := design.hinge_at(n.id)) is not None:
            paint_hinge(
                canvas, center, camera.scale(_HINGE_RADIUS_M), clockwise=hinge.swing_deg < 0
            )
        elif design.wheel_on(n.id) is None:
            paint_node(canvas, center, r_px)
        highlight: theme.Color | None = None
        if n.id in bad_nodes:
            highlight = theme.ERROR
        elif n.id == selected_node:
            highlight = theme.ACCENT
        elif n.id == hover_node:
            highlight = theme.HIGHLIGHT
        if highlight is not None:
            ring_r = max(r_px, 5) + 5
            canvas.circle(center, ring_r + 2, (*highlight, 60))
            canvas.ring(center, ring_r, highlight)
            canvas.ring(center, ring_r + 1, highlight)
