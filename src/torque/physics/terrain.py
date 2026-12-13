"""Endless, seeded terrain: a deterministic height function plus a chunk stream in the Space.

The height at x is a sum of value-noise layers: rolling hills, bumps and fine roughness.
Each layer's amplitude ramps up with distance at its own pace, and slopes are bounded by
the ratio of amplitude to wavelength. So the early track is drivable by anything, and later
sections test suspension, wheelbase and stability rather than throwing up unclimbable walls.
The function is pure and depends only on (seed, x), so chunks join exactly and the same
seed always gives the same track.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import pymunk

from torque.config import TerrainConfig
from torque.physics.world import CollisionType

_MASK64 = (1 << 64) - 1


@dataclass(frozen=True, slots=True)
class _Layer:
    wavelength_m: float
    amplitude_m: float
    """Peak amplitude once fully ramped in (slope is roughly 3 * amplitude / wavelength)."""
    ramp_fraction: float
    """Fraction of ``ramp_distance_m`` at which this layer reaches full amplitude."""


_LAYERS: tuple[_Layer, ...] = (
    _Layer(70.0, 5.0, 1.0),  # long hills
    _Layer(23.0, 1.6, 0.8),  # hills
    _Layer(7.5, 0.55, 0.5),  # bumps
    _Layer(2.6, 0.14, 0.35),  # rough ground
)
_WALL_X = -12.0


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

    def difficulty(self, x: float) -> float:
        """Progress through the ramp: 0 at the pad edge, 1 when fully ramped, then growing."""
        cfg = self.config
        travelled = max(0.0, x - cfg.start_pad_m)
        ramp = travelled / cfg.ramp_distance_m
        if ramp <= 1.0:
            return ramp
        return 1.0 + cfg.overdrive_per_km * (travelled - cfg.ramp_distance_m) / 1000.0

    def layer_amplitudes(self, x: float) -> list[float]:
        d = self.difficulty(x)
        overdrive = max(1.0, d)
        scale = self.config.amplitude_scale
        return [
            scale * layer.amplitude_m * min(1.0, d / layer.ramp_fraction) * overdrive
            for layer in _LAYERS
        ]

    def height(self, x: float) -> float:
        if x <= self.config.start_pad_m:
            return 0.0
        total = 0.0
        for k, (layer, amplitude) in enumerate(zip(_LAYERS, self.layer_amplitudes(x), strict=True)):
            if amplitude:
                offset = _value_noise(self.seed, k, self.config.start_pad_m / layer.wavelength_m)
                total += amplitude * (_value_noise(self.seed, k, x / layer.wavelength_m) - offset)
        return total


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
