"""Streams terrain chunks around the vehicle into the pymunk Space."""

from __future__ import annotations

import bisect
import itertools
import math
from dataclasses import dataclass, field

import pymunk

from torque.physics.terrain.caves import CLIFF_M
from torque.physics.terrain.generator import TerrainGenerator
from torque.physics.world import CollisionType

Point = tuple[float, float]

_WALL_X = -12.0
_SAME_X = 1e-6
_ROOF_RADIUS = 0.08


@dataclass(slots=True)
class TerrainChunk:
    index: int
    points: list[tuple[float, float]]
    shapes: list[pymunk.Segment]
    xs: list[float]
    roofs: list[list[Point]] = field(default_factory=list)
    """Cave roof lines over this chunk, each left to right."""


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

    def surface_y(self, x: float) -> float | None:
        """Height of the physical ground line at ``x``, or None where no chunk is loaded."""
        seg = self._segment_at(x)
        if seg is None:
            return None
        (x0, y0), (x1, y1) = seg
        t = 0.0 if x1 == x0 else (x - x0) / (x1 - x0)
        return y0 + (y1 - y0) * t

    def crossing(
        self, a: tuple[float, float], b: tuple[float, float]
    ) -> tuple[tuple[float, float], tuple[float, float]] | None:
        """Where the path a→b first crosses the ground line, with the ground's upward normal."""
        lo, hi = min(a[0], b[0]), max(a[0], b[0])
        best: tuple[float, tuple[float, float], tuple[float, float]] | None = None
        for p, q in self._segments_between(lo, hi):
            t = _intersect(a, b, p, q)
            if t is not None and (best is None or t < best[0]):
                dx, dy = q[0] - p[0], q[1] - p[1]
                length = math.hypot(dx, dy)
                point = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                best = (t, point, (-dy / length, dx / length))
        return None if best is None else (best[1], best[2])

    def normal_at(self, x: float) -> tuple[float, float]:
        """Upward unit normal of the ground line at ``x`` (straight up where none is loaded)."""
        seg = self._segment_at(x)
        if seg is None:
            return (0.0, 1.0)
        (x0, y0), (x1, y1) = seg
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        return (-dy / length, dx / length)

    def _segment_at(self, x: float) -> tuple[tuple[float, float], tuple[float, float]] | None:
        chunk = self._chunks.get(math.floor(x / self.config.chunk_length_m))
        if chunk is None:
            return None
        pts = chunk.points
        i = bisect.bisect_right(chunk.xs, x) - 1
        i = min(max(i, 0), len(pts) - 2)
        return pts[i], pts[i + 1]

    def _segments_between(self, x0: float, x1: float) -> list[tuple[Point, Point]]:
        length = self.config.chunk_length_m
        out: list[tuple[Point, Point]] = []
        for index in range(math.floor(x0 / length), math.floor(x1 / length) + 1):
            chunk = self._chunks.get(index)
            if chunk is None:
                continue
            first = max(0, bisect.bisect_right(chunk.xs, x0) - 1)
            last = min(len(chunk.points) - 1, bisect.bisect_left(chunk.xs, x1) + 1)
            out += itertools.pairwise(chunk.points[first : last + 1])
        return out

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
        ground = [
            pymunk.Segment(self._space.static_body, p, q, 0.05)
            for p, q in itertools.pairwise(points)
        ]
        shapes: list[pymunk.Segment] = list(ground)
        roofs = self._roof_lines(index)
        for roof in roofs:
            shapes += [
                pymunk.Segment(self._space.static_body, p, q, _ROOF_RADIUS)
                for p, q in itertools.pairwise(roof)
            ]
        shapes += self._cliffs(index)
        for s in shapes:
            self._style(s)
        for seg in ground:
            seg.friction = gen.friction_at((seg.a.x + seg.b.x) / 2)
        self._space.add(*shapes)
        return TerrainChunk(index, points, shapes, [p[0] for p in points], roofs)

    def _chunk_span(self, index: int) -> tuple[float, float]:
        length = self.config.chunk_length_m
        return index * length, (index + 1) * length

    def _roof_lines(self, index: int) -> list[list[Point]]:
        """The cave roof over chunk ``index``, sampled like the ground plus its corners."""
        gen = self.generator
        x0, x1 = self._chunk_span(index)
        lines: list[list[Point]] = []
        for cave in gen.caves_between(x0, x1):
            lo, hi = max(x0, cave.start), min(x1, cave.end)
            if hi - lo <= _SAME_X:
                continue
            xs = [x for x in self.sample_xs(index) if lo < x < hi]
            xs += [lo, hi, *(k for k in cave.knot_xs(lo, hi) if lo < k < hi)]
            xs.sort()
            clean = [xs[0]]
            for x in xs[1:]:
                if x - clean[-1] > _SAME_X:
                    clean.append(x)
            line: list[Point] = []
            for x in clean:
                y = gen.roof(x)
                if y is not None:
                    line.append((x, y))
            if len(line) >= 2:
                lines.append(line)
        return lines

    def _cliffs(self, index: int) -> list[pymunk.Segment]:
        """The cliff faces over the mouths and exits that fall in chunk ``index``."""
        gen = self.generator
        x0, x1 = self._chunk_span(index)
        out: list[pymunk.Segment] = []
        for cave in gen.caves_between(x0, x1):
            for x in (cave.start, cave.end):
                y = gen.roof(x)
                if x0 <= x < x1 and y is not None:
                    out.append(
                        pymunk.Segment(
                            self._space.static_body, (x, y), (x, y + CLIFF_M), _ROOF_RADIUS
                        )
                    )
        return out

    def _style(self, shape: pymunk.Segment) -> None:
        shape.friction = self.config.friction
        shape.collision_type = CollisionType.TERRAIN


def _intersect(
    a: tuple[float, float],
    b: tuple[float, float],
    p: tuple[float, float],
    q: tuple[float, float],
) -> float | None:
    """Fraction along a→b where it crosses segment p-q, or None if it does not."""
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = q[0] - p[0], q[1] - p[1]
    denom = rx * sy - ry * sx
    if denom == 0.0:
        return None
    wx, wy = p[0] - a[0], p[1] - a[1]
    t = (wx * sy - wy * sx) / denom
    u = (wx * ry - wy * rx) / denom
    if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
        return t
    return None
