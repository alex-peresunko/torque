"""Endless, seeded terrain: a deterministic height function plus a chunk stream in the Space.

The height at x is fractal value noise. Its amplitude and roughness grow with distance, so
the further a vehicle gets, the harder the ground. The function is pure and depends only on
(seed, x), so chunks join exactly and the same seed always gives the same track.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import pymunk

from torque.config import TerrainConfig
from torque.physics.world import CollisionType

_MASK64 = (1 << 64) - 1
# (wavelength in metres, base weight, how strongly roughness boosts it)
_OCTAVES: tuple[tuple[float, float, float], ...] = (
    (45.0, 1.00, 0.0),
    (17.0, 0.55, 0.3),
    (6.5, 0.22, 1.0),
    (2.3, 0.07, 1.6),
)
_WALL_X = -12.0
_BLEND_M = 25.0


def _hash_unit(seed: int, octave: int, i: int) -> float:
    """Deterministic pseudo-random value in [-1, 1] for a lattice point (splitmix64)."""
    z = (seed * 0x9E3779B97F4A7C15 + octave * 0xBF58476D1CE4E5B9 + i * 0x94D049BB133111EB) & _MASK64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
    z ^= z >> 31
    return (z / _MASK64) * 2.0 - 1.0


def _value_noise(seed: int, octave: int, t: float) -> float:
    i = math.floor(t)
    f = t - i
    s = f * f * (3.0 - 2.0 * f)  # smoothstep
    a, b = _hash_unit(seed, octave, i), _hash_unit(seed, octave, i + 1)
    return a + (b - a) * s


class TerrainGenerator:
    """Pure height function ``height(x)`` for one seed."""

    def __init__(self, seed: int, config: TerrainConfig) -> None:
        self.seed = seed
        self.config = config

    def difficulty(self, x: float) -> tuple[float, float]:
        """(amplitude in metres, roughness multiplier) at x."""
        cfg = self.config
        d = max(0.0, x - cfg.start_pad_m) / 1000.0
        amplitude = min(cfg.max_amplitude_m, cfg.base_amplitude_m + cfg.amplitude_growth_per_km * d)
        roughness = 1.0 + cfg.roughness_growth_per_km * d
        return amplitude, roughness

    def height(self, x: float) -> float:
        pad = self.config.start_pad_m
        if x <= pad:
            return 0.0
        amplitude, roughness = self.difficulty(x)
        total = 0.0
        norm = 0.0
        for k, (wavelength, weight, boost) in enumerate(_OCTAVES):
            w = weight * (1.0 + boost * (roughness - 1.0))
            total += w * _value_noise(self.seed, k, x / wavelength)
            norm += weight
        # remove the noise value at the pad edge so the ramp starts level, then ease in
        blend = min(1.0, (x - pad) / _BLEND_M)
        blend = blend * blend * (3.0 - 2.0 * blend)
        return blend * amplitude * (total / norm) * 2.0


@dataclass(slots=True)
class TerrainChunk:
    index: int
    points: list[tuple[float, float]]
    shapes: list[pymunk.Segment]


class TerrainStream:
    """Keeps terrain chunks around a moving x position present in a pymunk Space."""

    def __init__(self, generator: TerrainGenerator, space: pymunk.Space) -> None:
        self.generator = generator
        self.config = generator.config
        self._space = space
        self._chunks: dict[int, TerrainChunk] = {}
        wall = pymunk.Segment(space.static_body, (_WALL_X, -5.0), (_WALL_X, 30.0), 0.2)
        self._style(wall)
        space.add(wall)

    @property
    def chunks(self) -> list[TerrainChunk]:
        return [self._chunks[i] for i in sorted(self._chunks)]

    def update(self, x: float) -> None:
        cfg = self.config
        length = cfg.chunk_length_m
        first = math.floor(max(_WALL_X, x - cfg.keep_behind_m) / length)
        last = math.floor((x + cfg.generate_ahead_m) / length)
        for i in range(first, last + 1):
            if i not in self._chunks:
                self._chunks[i] = self._build_chunk(i)
        for i in [i for i in self._chunks if i < first]:
            self._space.remove(*self._chunks.pop(i).shapes)

    def _build_chunk(self, index: int) -> TerrainChunk:
        cfg = self.config
        steps = round(cfg.chunk_length_m / cfg.segment_length_m)
        x0 = index * cfg.chunk_length_m
        points = [
            (x, self.generator.height(x))
            for x in (x0 + k * cfg.segment_length_m for k in range(steps + 1))
        ]
        shapes = [pymunk.Segment(self._space.static_body, p, q, 0.05) for p, q in _pairs(points)]
        for s in shapes:
            self._style(s)
        self._space.add(*shapes)
        return TerrainChunk(index, points, shapes)

    def _style(self, shape: pymunk.Segment) -> None:
        shape.friction = self.config.friction
        shape.collision_type = CollisionType.TERRAIN


def _pairs(
    points: list[tuple[float, float]],
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    return list(itertools.pairwise(points))
