"""Crystals that light the Cavern: clusters on its far wall, roof and floor.

Paint only; each cluster is a function of its place on the track.
"""

from __future__ import annotations

import math

from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas, Lamp
from torque.game.ui import theme
from torque.physics.terrain import TerrainStream

_CELL_M = 4.6
_TONES: tuple[theme.Color, ...] = ((64, 220, 255), (150, 110, 255), (255, 96, 190), (70, 255, 190))


def _clusters(camera: Camera, terrain: TerrainStream) -> list[tuple[int, float, float, float]]:
    """Clusters in view as ``(cell, x, y, up)``; ``up`` -1 hangs from the roof."""
    gen = terrain.generator
    lo, hi = camera.visible_x_range(margin_m=4.0)
    out = []
    for cave in gen.caves_between(lo, hi):
        first, last = max(lo, cave.start + 2.0), min(hi, cave.end - 2.0)
        for i in range(math.floor(first / _CELL_M), math.ceil(last / _CELL_M)):
            x = (i + hash01(i, 401)) * _CELL_M
            roof = gen.roof(x)
            if not first <= x <= last or roof is None or hash01(i, 402) < 0.18:
                continue
            floor = gen.height(x)
            if hash01(i, 403) < 0.35:
                out.append((i, x, roof + 0.05, -1.0))
            else:
                # growing on the far wall, above the track
                out.append((i, x, floor + 0.4 + 1.6 * hash01(i, 404), 1.0))
    return out


def _tone(cell: int) -> theme.Color:
    # neighbours share a colour, so a stretch of cave has its own light
    return _TONES[int(hash01(cell // 4, 405) * len(_TONES))]


def crystal_lamps(camera: Camera, terrain: TerrainStream, night: float) -> list[Lamp]:
    return [
        Lamp(camera.world_to_screen(x, y + up * 0.4), camera.scale(5.2), _tone(i), 0.95 * night)
        for i, x, y, up in _clusters(camera, terrain)
    ]


def draw_crystals(canvas: Canvas, camera: Camera, terrain: TerrainStream) -> None:
    """Every cluster in view: a fan of faceted shards around a soft glow."""
    clusters = _clusters(camera, terrain)
    if not clusters:
        return
    with canvas.unlit():
        for i, x, y, up in clusters:
            tone = _tone(i)
            size = 0.55 + 0.5 * hash01(i, 406)
            center = camera.world_to_screen(x, y + up * size * 0.5)
            canvas.glow(center, round(camera.scale(size * 2.6) / 4) * 4 + 4, tone, 96)
            count = 5 + int(hash01(i, 407) * 3)
            order = sorted(range(count), key=lambda k: -abs(k - (count - 1) / 2))
            for k in order:
                a = (k / (count - 1) - 0.5) * 1.7 + (hash01(i * 13 + k, 408) - 0.5) * 0.25
                tall = size * (1.0 - 0.45 * abs(a)) * (0.7 + 0.4 * hash01(i * 13 + k, 409))
                _shard(
                    canvas,
                    camera,
                    (x + a * 0.12, y),
                    along=(math.sin(a), up * math.cos(a)),
                    tall=tall,
                    tone=tone,
                )


def _shard(
    canvas: Canvas,
    camera: Camera,
    root: tuple[float, float],
    *,
    along: tuple[float, float],
    tall: float,
    tone: theme.Color,
) -> None:
    (x, y), (dx, dy) = root, along
    nx, ny = -dy, dx
    half = tall * 0.13

    def at(t: float, side: float) -> tuple[float, float]:
        return camera.world_to_screen(
            x + dx * tall * t + nx * half * side, y + dy * tall * t + ny * half * side
        )

    dark, light = theme.shade(tone, 0.42), theme.shade(tone, 1.45)
    canvas.polygon([at(0, 0.8), at(0.76, 1.0), at(1.0, 0.0), at(0.72, -0.15), at(0, -0.1)], dark)
    canvas.polygon(
        [at(0, -0.1), at(0.72, -0.15), at(1.0, 0.0), at(0.76, -1.0), at(0, -0.8)],
        theme.shade(tone, 0.85),
    )
    canvas.line(at(0.1, -0.12), at(0.72, -0.15), max(1.0, camera.scale(0.018)), light)
    canvas.line(at(0.72, -0.15), at(0.99, 0.0), max(1.0, camera.scale(0.018)), light)
