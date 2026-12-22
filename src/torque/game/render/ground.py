"""Flat-vector drawing of the ground: terrain, caves, rocks, soil detail and plants."""

from __future__ import annotations

import itertools
import math
import weakref
from collections.abc import Callable, Sequence
from functools import lru_cache

import pygame

from torque.game.render import textures
from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import AnyColor, Canvas
from torque.game.ui import theme
from torque.physics.terrain import FeatureKind, TerrainGenerator, TerrainStream, ZoneKind
from torque.physics.terrain.caves import Cave

Point = tuple[float, float]
HeightFn = Callable[[float], float]

_GRASS_M = 0.22
_DECOR_CELL_M = 0.9

_SOIL_TILE_M = 6.0
_CAP_TILE_M = 2.5
_ROCK_TILE_M = 4.0
"""World size of one repeat of the soil, surface and rock detail textures."""


_MAX_KNOWN = 40_000
_Known = tuple[dict[float, float], dict[float, float], dict[float, float | None]]
_KNOWN: weakref.WeakKeyDictionary[TerrainGenerator, _Known] = weakref.WeakKeyDictionary()


class _Shape:
    """The track's heights, remembered: painters ask for the same fixed points every frame."""

    def __init__(self, generator: TerrainGenerator) -> None:
        self._gen = generator
        self._hills, self._ground, self._roofs = _KNOWN.setdefault(generator, ({}, {}, {}))
        for known in (self._hills, self._ground, self._roofs):
            if len(known) > _MAX_KNOWN:
                known.clear()

    def hill(self, x: float) -> float:
        y = self._hills.get(x)
        if y is None:
            y = self._hills[x] = self._gen.hill_height(x)
        return y

    def height(self, x: float) -> float:
        y = self._ground.get(x)
        if y is None:
            y = self._ground[x] = self._gen.height(x)
        return y

    def roof(self, x: float) -> float | None:
        if x not in self._roofs:
            self._roofs[x] = self._gen.roof(x)
        return self._roofs[x]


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


def palette_at(terrain: TerrainStream, x: float) -> theme.GroundPalette:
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
    return theme.lerp_color(palette_at(terrain, x).top, theme.DUST_LIGHT, 0.65)


_SUN_DEPTH_M = 5.0
"""Daylight has left the soil this far under the surface."""
_DEEP: theme.Color = (10, 8, 18)


def draw_terrain(canvas: Canvas, camera: Camera, terrain: TerrainStream) -> None:
    """Visible ground: far canyon wall, zone-coloured strata and cap, then the rocks."""
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    points = [p for chunk in terrain.chunks for p in chunk.points if x0 <= p[0] <= x1]
    if len(points) < 2:
        return
    gen = _Shape(terrain.generator)
    rocks = [_rock_height(terrain, x) for x, _ in points]
    ground = [(x, y - r) for (x, y), r in zip(points, rocks, strict=True)]
    hills = [gen.hill(x) for x, _ in points]
    _draw_far_wall(canvas, camera, ground, hills, palette_at(terrain, points[0][0]))

    start = 0
    palette = palette_at(terrain, points[0][0])
    for i in range(1, len(points)):
        here = palette_at(terrain, (points[i - 1][0] + points[i][0]) / 2)
        if here is not palette:
            draw_ground(canvas, camera, ground[start:i], gen.height, palette, base=hills[start:i])
            start, palette = i - 1, here
    draw_ground(canvas, camera, ground[start:], gen.height, palette, base=hills[start:])
    draw_depth(canvas, camera, [(x, max(y, h)) for (x, y), h in zip(ground, hills, strict=True)])
    _draw_rocks(canvas, camera, terrain, x0, x1)


def draw_depth(canvas: Canvas, camera: Camera, surface: Sequence[Point]) -> None:
    """The light dying out in the earth: darker the deeper below ``surface``."""
    top = [camera.world_to_screen(x, y - 0.3) for x, y in surface]
    low = [camera.world_to_screen(x, y - _SUN_DEPTH_M) for x, y in surface]
    canvas.gradient_strip(top, low, (*_DEEP, 0), (*_DEEP, 205))
    bottom = canvas.get_height() + 10.0
    if min(y for _, y in low) < bottom:
        floor = [(x, max(y, bottom)) for x, y in low]
        canvas.gradient_strip(low, floor, (*_DEEP, 205), (*_DEEP, 205))


# ---- caves ----------------------------------------------------------------------------------


def _roof_lines(camera: Camera, terrain: TerrainStream) -> list[tuple[Cave, list[Point]]]:
    """Every cave roof in view, sampled like the physics roof (world metres)."""
    gen = terrain.generator
    shape = _Shape(gen)
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    step = gen.config.segment_length_m
    out: list[tuple[Cave, list[Point]]] = []
    for cave in gen.caves_between(x0, x1):
        lo, hi = max(x0, cave.start), min(x1, cave.end)
        if hi <= lo:
            continue
        xs = {lo, hi, *cave.knot_xs(lo, hi)}
        xs.update(k * step for k in range(math.ceil(lo / step), math.floor(hi / step) + 1))
        line = [(x, y) for x in sorted(xs) if (y := shape.roof(x)) is not None]
        if len(line) >= 2:
            out.append((cave, line))
    return out


def inside_cave(camera: Camera, terrain: TerrainStream) -> bool:
    """Whether rock fills the whole view, so nothing behind the cave shows."""
    x0, x1 = camera.visible_x_range(margin_m=0.5)
    return any(c.start <= x0 and x1 <= c.end for c in terrain.generator.caves_between(x0, x1))


def draw_cave_backs(canvas: Canvas, camera: Camera, terrain: TerrainStream) -> None:
    """The dark far wall of each cave in view, from its roof down behind the floor."""
    gen = _Shape(terrain.generator)
    for cave, line in _roof_lines(camera, terrain):
        floor = [(x, gen.height(x) - 3.0) for x, _ in reversed(line)]
        wall = [camera.world_to_screen(x, y) for x, y in (*line, *floor)]
        _textured(canvas, camera, wall, textures.rock(), theme.CAVE_WALL, tile_m=_ROCK_TILE_M)
        mist = [camera.world_to_screen(x, gen.height(x) + 2.6) for x, _ in line]
        low = [camera.world_to_screen(x, gen.height(x) - 0.4) for x, _ in line]
        canvas.gradient_strip(mist, low, (*theme.CAVE_MIST, 0), (*theme.CAVE_MIST, 150))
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
    for run in _walkable(top):
        canvas.polyline(run, max(2.0, camera.scale(0.05)), palette.cap_light)
    x0, x1 = points[0][0], points[-1][0]
    if palette.stones:
        _draw_surface_stones(canvas, camera, x0=x0, x1=x1, height=height, palette=palette)
    if palette.shrubs:
        _draw_shrubs(canvas, camera, x0=x0, x1=x1, height=height)
    if palette.tufts and not canvas.rich:  # a rich canvas grows real grass instead
        _draw_tufts(canvas, camera, x0=x0, x1=x1, height=height, palette=palette)
    if palette.flowers:
        _draw_flowers(canvas, camera, x0=x0, x1=x1, height=height, palette=palette)


def _walkable(line: Sequence[Point]) -> list[list[Point]]:
    """The parts of a screen ``line`` that are not cliffs, which catch no light on top."""
    runs: list[list[Point]] = [[]]
    for a, b in itertools.pairwise(line):
        if abs(b[1] - a[1]) > 3.0 * abs(b[0] - a[0]):
            runs.append([])
            continue
        if not runs[-1]:
            runs[-1].append(a)
        runs[-1].append(b)
    return [r for r in runs if len(r) >= 2]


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
    shape = _Shape(gen)
    if gen.config.amplitude_scale == 0.0:
        return
    for zone in gen.plan.zones_between(max(x0, gen.config.start_pad_m), x1):
        for feature in zone.features:
            if feature.kind is not FeatureKind.ROCKS or feature.end < x0 or feature.start > x1:
                continue
            for k, rock in enumerate(_split_rocks(feature.knots)):
                _draw_rock(canvas, camera, shape.hill, rock, k)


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
