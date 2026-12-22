"""The River's water and the Bog's mud: the pools themselves, splashes where parts hit them,
and bubbles.

The water is drawn twice: a deep body behind the vehicle that hides the basin floor, and a
thin tint in front of it, so whatever is under the surface looks wet. The surface waves are
only paint; the physics water is flat. Splashes and bubbles have their own random generator,
so they never touch the simulation or replays.
"""

from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.terrain import TerrainStream
from torque.physics.terrain.pools import Pool

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class _Look:
    deep: theme.RGBA
    """The body behind the vehicle."""
    shallow: theme.Color
    """Lighter fill near the surface, and the tint in front of the vehicle."""
    tint: int
    """Alpha of the tint in front: how much of a part under the surface shows."""
    foam: theme.Color
    wave: float
    """Wave height, as a share of the water's."""


_WATER = _Look((28, 86, 112, 236), (74, 176, 196), 78, (214, 238, 240), 1.0)
_MUD = _Look((*theme.shade(theme.MUD, 0.8), 252), theme.MUD, 215, (176, 150, 118), 0.25)
_MUD_SHEEN: theme.Color = (196, 206, 214)
"""The sky reflected in wet mud."""
_ABYSS: theme.Color = (10, 34, 62)
_FOAM: theme.Color = _WATER.foam
_WAVE_STEP_M = 0.16
_MAX_DROPS = 260
_GRAVITY = -9.81


def _wave(x: float, t: float, size: float = 1.0) -> float:
    """Height of the painted surface over the still water line."""
    return size * (0.045 * math.sin(x * 2.1 - t * 2.4) + 0.03 * math.sin(x * 4.7 + t * 3.1))


def _wet_runs(terrain: TerrainStream, pool: Pool, x0: float, x1: float) -> list[list[Point]]:
    """Stretches of the pool's floor under its surface, each with the shore points at its ends."""
    level = pool.level
    lo, hi = max(x0, pool.start), min(x1, pool.end)
    points = [p for chunk in terrain.chunks for p in chunk.points if lo <= p[0] <= hi]
    runs: list[list[Point]] = []
    run: list[Point] = []
    prev: Point | None = None
    for x, y in points:
        if y < level:
            if not run and prev is not None and prev[1] >= level:
                run.append(_shore(prev, (x, y), level))
            run.append((x, y))
        elif run:
            if prev is not None:
                run.append(_shore(prev, (x, y), level))
            runs.append(run)
            run = []
        prev = (x, y)
    if run:
        runs.append(run)
    return [r for r in runs if len(r) >= 2]


def _shore(a: Point, b: Point, level: float) -> Point:
    t = (level - a[1]) / (b[1] - a[1]) if b[1] != a[1] else 0.0
    return (a[0] + (b[0] - a[0]) * t, level)


def _surface(run: list[Point], level: float, t: float, size: float) -> list[Point]:
    """The waving surface over a wet run, left to right."""
    xa, xb = run[0][0], run[-1][0]
    n = max(2, math.ceil((xb - xa) / _WAVE_STEP_M))
    out = []
    for i in range(n + 1):
        x = xa + (xb - xa) * i / n
        edge = min(1.0, (x - xa) / 0.6, (xb - x) / 0.6)
        out.append((x, level + _wave(x, t * size, size) * max(0.0, edge)))
    return out


def draw_water(
    canvas: Canvas, camera: Camera, terrain: TerrainStream, t: float, *, front: bool
) -> None:
    """Every pool in view: the deep body (``front`` False) or the tint and surface over it."""
    x0, x1 = camera.visible_x_range(margin_m=1.0)
    for pool in terrain.generator.pools_between(x0, x1):
        look = _MUD if pool.mud else _WATER
        for run in _wet_runs(terrain, pool, x0, x1):
            top = _surface(run, pool.level, t, look.wave)
            body = [camera.world_to_screen(x, y) for x, y in [*top, *reversed(run)]]
            if not front:
                canvas.polygon(body, look.deep)
                if not pool.mud:
                    xs = [x for x, _ in run]
                    floor = [(x, min(y, _floor_at(run, xs, x))) for x, y in top]
                    canvas.gradient_strip(
                        [camera.world_to_screen(x, y) for x, y in top],
                        [camera.world_to_screen(x, y) for x, y in floor],
                        (*look.shallow, 120),
                        (*_ABYSS, 200),
                    )
                _draw_depth_bands(canvas, camera, run, top, look.shallow)
                continue
            canvas.polygon(body, (*look.shallow, look.tint))
            line = [camera.world_to_screen(x, y) for x, y in top]
            xs = [x for x, _ in run]
            floor = [camera.world_to_screen(x, min(y, _floor_at(run, xs, x))) for x, y in top]
            canvas.mirror(
                line,
                floor,
                alpha=95 if pool.mud else 215,
                fade=camera.scale(0.5 if pool.mud else 1.5),
                ripple=1.0 if pool.mud else 4.0,
                time=t,
            )
            canvas.polyline(line, max(1.5, camera.scale(0.035)), look.foam)
            if pool.mud:
                _draw_glints(canvas, camera, top, 0.0, (*_MUD_SHEEN, 90), depth=0.035)
                _draw_mud_blobs(canvas, camera, top, t)
            else:
                _draw_glints(canvas, camera, top, t, (*_FOAM, 150))


def _draw_depth_bands(
    canvas: Canvas, camera: Camera, run: list[Point], top: list[Point], color: theme.Color
) -> None:
    """Lighter water near the surface, fading toward the bottom."""
    xs = [x for x, _ in run]
    floor = [_floor_at(run, xs, x) for x, _ in top]
    for depth, alpha in ((0.25, 70), (0.6, 40)):
        lower = [(x, max(y - depth, f)) for (x, y), f in zip(top, floor, strict=True)]
        poly = [*top, *reversed(lower)]
        canvas.polygon([camera.world_to_screen(x, y) for x, y in poly], (*color, alpha))


def _floor_at(run: list[Point], xs: list[float], x: float) -> float:
    i = min(max(bisect.bisect_right(xs, x) - 1, 0), len(run) - 2)
    (xa, ya), (xb, yb) = run[i], run[i + 1]
    return ya + (yb - ya) * ((x - xa) / (xb - xa) if xb != xa else 0.0)


def _draw_glints(
    canvas: Canvas,
    camera: Camera,
    top: list[Point],
    t: float,
    color: theme.RGBA,
    *,
    depth: float = 0.06,
) -> None:
    """Short glints of sky that drift along the surface (still, on mud: ``t`` 0)."""
    width = max(1.0, camera.scale(0.03))
    for i, (x, y) in enumerate(top[1:-1], start=1):
        phase = math.sin(x * 1.3 + t * 1.7) + math.sin(x * 0.57 - t * 0.9)
        if phase > 1.35 and i + 1 < len(top):
            a = camera.world_to_screen(x, y - depth)
            b = camera.world_to_screen(top[i + 1][0], top[i + 1][1] - depth)
            canvas.line(a, b, width, color)


def _draw_mud_blobs(canvas: Canvas, camera: Camera, top: list[Point], t: float) -> None:
    """Slow bubbles swelling and popping on the mud."""
    for x, y in top[1:-1]:
        cell = math.floor(x * 1.7)
        phase = (t * 0.35 + (cell * 0.618) % 1.0) % 1.0
        if (cell * 7) % 5 or phase > 0.7:
            continue
        r = camera.scale(0.05 + 0.08 * phase)
        center = camera.world_to_screen(x, y + 0.01)
        canvas.circle(center, r, (*theme.shade(theme.MUD, 1.2), 230))
        canvas.ring(center, r, (*_MUD.foam, 160))


@dataclass
class _Drop:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    size: float
    color: theme.Color = _FOAM
    bubble: bool = False
    floor: float = 0.0
    """Bubbles burst here (the surface); drops vanish once they fall back below it."""
    age: float = 0.0


class Splashes:
    """Spray thrown up where parts hit the water, and bubbles from a driver under it."""

    def __init__(self, seed: int = 0) -> None:
        self.drops: list[_Drop] = []
        self._rng = random.Random(seed ^ 0x5A1A5)
        self._bubble_wait = 0.0

    def update(
        self,
        dt: float,
        splashes: list[tuple[float, float, float, bool]],
        diver: Point | None = None,
        surface: float | None = None,
    ) -> None:
        """Move the spray; throw new spray for each ``(x, level, speed, mud)`` splash, and let
        bubbles rise from ``diver`` while it is under the ``surface``."""
        rng = self._rng
        for d in self.drops:
            d.age += dt
            if d.bubble:
                d.x += math.sin(d.age * 9.0 + d.size * 40.0) * 0.3 * dt
                d.y += d.vy * dt
            else:
                d.vy += _GRAVITY * dt
                d.x += d.vx * dt
                d.y += d.vy * dt
        self.drops = [
            d
            for d in self.drops
            if d.age < d.life and ((d.y < d.floor) if d.bubble else (d.vy > 0 or d.y > d.floor))
        ]
        for x, level, speed, mud in splashes:
            count = min(28, int(6 + speed * 3))
            color = _MUD.shallow if mud else _FOAM
            for _ in range(count):
                if len(self.drops) >= _MAX_DROPS:
                    break
                up = rng.uniform(0.5, 1.0) * min(7.0, 1.5 + speed * 0.7)
                self.drops.append(
                    _Drop(
                        x + rng.uniform(-0.3, 0.3),
                        level,
                        rng.uniform(-1.6, 1.6),
                        up,
                        rng.uniform(0.6, 1.2),
                        rng.uniform(0.02, 0.055),
                        color,
                        floor=level,
                    )
                )
        if diver is None or surface is None or dt <= 0.0:
            return
        self._bubble_wait -= dt
        if self._bubble_wait <= 0.0 and len(self.drops) < _MAX_DROPS:
            self._bubble_wait = rng.uniform(0.08, 0.22)
            self.drops.append(
                _Drop(
                    diver[0] + rng.uniform(-0.15, 0.15),
                    diver[1] + 0.2,
                    0.0,
                    rng.uniform(0.8, 1.4),
                    4.0,
                    rng.uniform(0.04, 0.09),
                    bubble=True,
                    floor=surface,
                )
            )

    def draw(self, canvas: Canvas, camera: Camera) -> None:
        for d in self.drops:
            fade = 1.0 - d.age / d.life
            center = camera.world_to_screen(d.x, d.y)
            radius = max(1.0, camera.scale(d.size))
            if d.bubble:
                canvas.ring(center, radius, (*d.color, 200))
            else:
                canvas.circle(center, radius, (*d.color, int(60 + 180 * fade)))
