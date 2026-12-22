"""Living grass: thousands of blades that sway in the wind and part around the wheels.

Only a rich canvas draws them (:meth:`Canvas.mesh`); the software canvas keeps the painted
tufts. Every blade is a function of its place on the track, so nothing is stored.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

import numpy as np
import pygame

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.ground import palette_at
from torque.game.render.moods import Mood
from torque.game.ui import theme
from torque.physics.terrain import TerrainStream

_TABLE = 8192
_STEEPEST = 1.6
"""Grass does not grow on ground steeper than this."""
_PALETTE_M = 1.0


@lru_cache(maxsize=1)
def _table() -> np.ndarray:
    """Random numbers for blades, by cell."""
    return np.random.default_rng(97).random((_TABLE, 6))


def draw_grass(
    canvas: Canvas,
    camera: Camera,
    terrain: TerrainStream,
    mood: Mood,
    wheels: Sequence[tuple[float, float, float]] = (),
    *,
    front: bool,
) -> None:
    """The blades behind the vehicle, or the shorter ones in ``front`` of it, which
    ``wheels`` (x, bottom, radius) press down."""
    if not canvas.rich or camera.scale(0.2) < 4.0:
        return
    x0, x1 = camera.visible_x_range(margin_m=0.5)
    points = [p for chunk in terrain.chunks for p in chunk.points if x0 - 2 <= p[0] <= x1 + 2]
    if len(points) < 2:
        return
    # sparser when zoomed out, but always the same blades: only every 2nd, 4th... of them
    step = 0.04 if camera.ppm >= 45 else 0.08 if camera.ppm >= 25 else 0.16
    stride = round(step / 0.04)
    cells = np.arange(int(np.floor(x0 / step)), int(np.ceil(x1 / step))) * stride
    r = _table()[(cells + (4099 if front else 0)) % _TABLE]
    xs = (cells + r[:, 0]) * 0.04
    px, py = np.array(points).T
    ground = np.interp(xs, px, py)
    slope = (np.interp(xs + 0.06, px, py) - np.interp(xs - 0.06, px, py)) / 0.12

    # the zone's colours, sampled along the track; bare zones grow nothing
    spots = np.arange(x0 - 1.0, x1 + 2.0, _PALETTE_M)
    palettes = [palette_at(terrain, float(x)) for x in spots]
    grows = np.array([1.0 if p.tufts else 0.0 for p in palettes])
    lush = np.interp(xs, spots, grows)
    for pool in terrain.generator.pools_between(x0, x1):
        lush[(xs > pool.start) & (xs < pool.end) & (ground < pool.level + 0.05)] = 0.0
    keep = (np.abs(slope) < _STEEPEST) & (lush > r[:, 5])
    if not keep.any():
        return
    xs, ground, slope, r, lush = xs[keep], ground[keep], slope[keep], r[keep], lush[keep]

    clump = 0.62 + 0.38 * np.sin(xs * 1.9 + 1.7 * np.sin(xs * 0.43))
    tall = (0.1 + 0.2 * r[:, 1] ** 1.6) * clump * (0.62 if front else 1.15)
    tall[r[:, 4] > 0.975] *= 1.7  # the odd long stem
    t = pygame.time.get_ticks() / 1000
    wind = 0.3 * np.sin(t * 1.5 - xs * 0.32) + 0.16 * np.sin(t * 3.3 - xs * 1.4 + r[:, 2] * 2)
    lean = (r[:, 3] - 0.5) * 0.9 + wind
    for wx, bottom, radius in wheels:
        d = xs - wx
        near = np.clip(1.0 - np.abs(d) / (radius * 0.75), 0.0, 1.0)
        near = near * (np.abs(bottom - ground) < 0.3)
        lean = lean + np.sign(d) * near * 1.6
        tall = tall * (1.0 - 0.6 * near)

    root, body, top = _tones(xs, spots, palettes, vary=r[:, 2:3], mood=mood, front=front)
    half = np.maximum(0.8, (0.012 + 0.008 * r[:, 2]) * camera.ppm)
    corners = _blades(camera, np.stack((xs, ground)), half, tall, lean)
    colors = np.full((len(xs) * 3, 3, 4), 255.0)
    for k, tri_tones in enumerate(((root, root, body), (root, body, body), (body, body, top))):
        for c, value in enumerate(tri_tones):
            colors[k::3, c, :3] = np.minimum(value, 255.0)
    canvas.mesh(corners, colors)


def _blades(
    camera: Camera, roots: np.ndarray, half: np.ndarray, tall: np.ndarray, lean: np.ndarray
) -> np.ndarray:
    """Three triangles a blade, on screen: ``roots`` in the world, bent over by ``lean``."""
    s = camera.ppm
    ox, oy = camera.world_to_screen(0.0, 0.0)
    rx, ry = ox + roots[0] * s, oy - roots[1] * s + 2.0
    h = tall * s
    mx, my = rx + lean * h * 0.32, ry - h * 0.55
    tx, ty = rx + lean * h, ry - h * (1.0 - 0.16 * np.minimum(lean * lean, 3.0))
    corners = np.empty((len(rx) * 3, 3, 2))
    left, right = (rx - half, ry), (rx + half, ry)
    ml, mr, tip = (mx - half * 0.7, my), (mx + half * 0.7, my), (tx, ty)
    for k, tri in enumerate(((left, right, mr), (left, mr, ml), (ml, mr, tip))):
        for c, (cx, cy) in enumerate(tri):
            corners[k::3, c, 0], corners[k::3, c, 1] = cx, cy
    return corners


def _tones(
    xs: np.ndarray,
    spots: np.ndarray,
    palettes: Sequence[theme.GroundPalette],
    *,
    vary: np.ndarray,
    mood: Mood,
    front: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every blade's colours at its root, middle and sunlit tip."""

    def tone(name: str) -> np.ndarray:
        table = np.array([getattr(p, name) for p in palettes], dtype=float)
        return np.stack([np.interp(xs, spots, table[:, c]) for c in range(3)], axis=1)

    root = tone("cap_dark") * ((0.85 if front else 0.61) + 0.2 * vary)
    body = tone("cap") * (0.8 + 0.3 * vary) * (1.0 if front else 0.88)
    top = tone("cap_light") * (0.86 + 0.2 * vary) * 0.72 + np.array(mood.sun) * 0.28
    return root, body, top * (1.0 if front else 0.94)
