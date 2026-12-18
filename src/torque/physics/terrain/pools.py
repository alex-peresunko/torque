"""Pools: the water that fills a River zone's basins.

Each basin is a :data:`~torque.physics.terrain.features.FeatureKind.POOL` feature; its water
is flat and stands a little below the lower of its two banks, so it never spills. Pure: a
pool depends only on the terrain it sits in.
"""

from __future__ import annotations

from dataclasses import dataclass

FREEBOARD_M = 0.3
"""How far the water stands below the lower bank."""


@dataclass(frozen=True, slots=True)
class Pool:
    start: float
    end: float
    level: float
    """Height of the flat water surface."""

    def contains(self, x: float) -> bool:
        return self.start <= x <= self.end

    def depth(self, x: float, y: float) -> float:
        """How far ``(x, y)`` is under the surface (negative above it, or outside the pool)."""
        if not self.contains(x):
            return -1e9
        return self.level - y


def level_in(pools: list[Pool], x: float) -> float | None:
    """The water surface over ``x``, if any pool covers it."""
    for p in pools:
        if p.start <= x <= p.end:
            return p.level
    return None
