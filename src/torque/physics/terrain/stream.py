"""Streams terrain chunks around the vehicle into the pymunk Space."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import pymunk

from torque.physics.terrain.generator import TerrainGenerator
from torque.physics.world import CollisionType

_WALL_X = -12.0
_SAME_X = 1e-6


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

    def sample_xs(self, index: int) -> list[float]:
        """Uniform samples over chunk ``index`` plus every feature corner inside it."""
        cfg = self.config
        steps = round(cfg.chunk_length_m / cfg.segment_length_m)
        x0 = index * cfg.chunk_length_m
        x1 = x0 + cfg.chunk_length_m
        xs = [x0 + k * cfg.segment_length_m for k in range(steps)] + [x1]
        xs += [k for k in self.generator.knot_xs(x0, x1) if x0 < k < x1]
        xs.sort()
        out = [xs[0]]
        for x in xs[1:]:
            if x - out[-1] > _SAME_X:
                out.append(x)
        out[-1] = x1
        return out

    def _build_chunk(self, index: int) -> TerrainChunk:
        gen = self.generator
        points = [(x, gen.height(x)) for x in self.sample_xs(index)]
        shapes = [
            pymunk.Segment(self._space.static_body, p, q, 0.05)
            for p, q in itertools.pairwise(points)
        ]
        for s in shapes:
            self._style(s)
        self._space.add(*shapes)
        return TerrainChunk(index, points, shapes)

    def _style(self, shape: pymunk.Segment) -> None:
        shape.friction = self.config.friction
        shape.collision_type = CollisionType.TERRAIN
