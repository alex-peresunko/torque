"""Decorative background for the Run scene: sky, sun, drifting clouds and parallax hills.

Purely cosmetic: none of this touches the physics. Hill shapes come from a small seeded
sum of sines so they are cheap to evaluate for every screen column.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pygame

from torque.game.render import prims
from torque.game.render.camera import Camera
from torque.game.ui import theme

_HILL_STEP_PX = 8


def hash01(i: int, salt: int = 0) -> float:
    """Deterministic pseudo-random value in [0, 1) for an integer cell."""
    x = (i * 374_761_393 + salt * 668_265_263 + 0x9E3779B9) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1_274_126_177) & 0xFFFFFFFF
    return (x ^ (x >> 16)) / 4_294_967_296


@dataclass(frozen=True)
class _HillLayer:
    color: theme.Color
    parallax: float  # fraction of camera motion this layer follows
    base: float  # baseline as a fraction of screen height
    amplitude_px: float
    wavelength_px: float
    trees: bool


_LAYERS = (
    _HillLayer(theme.HILL_FAR, 0.12, 0.50, 70, 900, trees=False),
    _HillLayer(theme.HILL_MID, 0.25, 0.58, 55, 620, trees=True),
    _HillLayer(theme.HILL_NEAR, 0.45, 0.68, 40, 420, trees=True),
)


def _make_cloud(rng: random.Random, scale: float) -> pygame.Surface:
    w, h = round(220 * scale), round(90 * scale)
    k = 2
    big = pygame.Surface((w * k, h * k), pygame.SRCALPHA)
    base_y = h * k * 0.78
    puffs = [
        (0.22, 0.20),
        (0.40, 0.34),
        (0.60, 0.28),
        (0.78, 0.18),
    ]
    for fx, fr in puffs:
        r = (fr + rng.uniform(-0.04, 0.05)) * w * k * 0.62
        cx = fx * w * k
        pygame.draw.circle(big, theme.CLOUD_SHADE, (cx, base_y - r * 0.55 + 6 * k), r)
    for fx, fr in puffs:
        r = (fr + rng.uniform(-0.03, 0.03)) * w * k * 0.6
        cx = fx * w * k
        pygame.draw.circle(big, theme.CLOUD, (cx, base_y - r * 0.6), r)
    pygame.draw.rect(
        big, theme.CLOUD, (w * k * 0.2, base_y - 14 * k * scale, w * k * 0.6, 14 * k * scale)
    )
    pygame.draw.rect(big, (0, 0, 0, 0), (0, base_y, w * k, h * k))
    image = pygame.transform.smoothscale(big, (w, h))
    image.set_alpha(225)
    return image


@dataclass
class _Cloud:
    image: pygame.Surface
    x: float  # px in a wrapped band
    y: float
    parallax: float
    speed: float  # px per second drift


class Backdrop:
    def __init__(self, size: tuple[int, int], seed: int = 0) -> None:
        self.size = size
        w, h = size
        rng = random.Random(seed)
        self.sky = prims.vertical_gradient(size, theme.SKY_STOPS).copy()
        sun = (round(w * 0.78), round(h * 0.24))
        glow = prims.radial_glow(220, theme.SUN, 120)
        self.sky.blit(glow, (sun[0] - 220, sun[1] - 220))
        prims.circle(self.sky, sun, 34, theme.SUN)
        self._band = w + 500
        self.clouds = [
            _Cloud(
                _make_cloud(rng, rng.uniform(0.55, 1.15)),
                rng.uniform(0, self._band),
                rng.uniform(h * 0.06, h * 0.38),
                rng.uniform(0.02, 0.06),
                rng.uniform(4, 10),
            )
            for _ in range(6)
        ]
        self.clouds.sort(key=lambda c: c.parallax)
        self._phases = [[rng.uniform(0, math.tau) for _ in range(3)] for _ in _LAYERS]
        self.time = 0.0

    def update(self, dt: float) -> None:
        self.time += dt

    def draw(self, surface: pygame.Surface, camera: Camera) -> None:
        surface.blit(self.sky, (0, 0))
        cam_px = camera.cx * camera.ppm
        for cloud in self.clouds:
            x = (cloud.x - cam_px * cloud.parallax + self.time * cloud.speed) % self._band - 250
            surface.blit(cloud.image, (round(x), round(cloud.y)))
        for layer, phases in zip(_LAYERS, self._phases, strict=True):
            self._draw_hills(surface, camera, layer, phases)

    def _hill_height(self, u: float, layer: _HillLayer, phases: list[float]) -> float:
        k = math.tau / layer.wavelength_px
        return layer.amplitude_px * (
            0.6 * math.sin(u * k + phases[0])
            + 0.3 * math.sin(u * k * 2.3 + phases[1])
            + 0.1 * math.sin(u * k * 5.1 + phases[2])
        )

    def _draw_hills(
        self, surface: pygame.Surface, camera: Camera, layer: _HillLayer, phases: list[float]
    ) -> None:
        w, h = self.size
        offset_x = camera.cx * camera.ppm * layer.parallax
        # follow the camera vertically a little, so climbing reveals more sky
        base = h * layer.base + camera.cy * camera.ppm * layer.parallax * 0.5
        points: list[tuple[float, float]] = [(0, h)]
        for sx in range(0, w + _HILL_STEP_PX, _HILL_STEP_PX):
            u = sx + offset_x
            points.append((sx, base - self._hill_height(u, layer, phases)))
        points.append((w, h))
        prims.polygon(surface, points, layer.color)
        if layer.trees:
            self._draw_trees(surface, layer, phases, offset_x, base)

    def _draw_trees(
        self,
        surface: pygame.Surface,
        layer: _HillLayer,
        phases: list[float],
        offset_x: float,
        base: float,
    ) -> None:
        w = self.size[0]
        cell = 46.0
        color = theme.shade(layer.color, 0.86)
        size = 1.0 if layer.parallax > 0.3 else 0.7
        first = math.floor(offset_x / cell)
        for i in range(first, first + int(w / cell) + 2):
            r = hash01(i, round(layer.parallax * 100))
            if r > 0.35:
                continue
            u = i * cell + r * cell
            sx = u - offset_x
            ground = base - self._hill_height(u, layer, phases)
            height = (26 + 30 * hash01(i, 7)) * size
            half = height * 0.32
            prims.polygon(
                surface,
                [(sx, ground - height), (sx + half, ground + 2), (sx - half, ground + 2)],
                color,
            )
