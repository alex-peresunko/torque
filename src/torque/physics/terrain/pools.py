"""Pools: the water that fills a River's basins, and the mud that fills a Bog's pits.

Each basin is a :data:`~torque.physics.terrain.features.FeatureKind.POOL` feature and each
pit a :data:`~torque.physics.terrain.features.FeatureKind.MUD` one; the fill is flat and
stands a little below the lower of its two banks, so it never spills. Pure: a pool depends
only on the terrain it sits in.
"""

from __future__ import annotations

from dataclasses import dataclass

FREEBOARD_M = 0.3
"""How far the water stands below the lower bank."""
MUD_FREEBOARD_M = 0.04
"""Mud fills its pit nearly to the brim."""


@dataclass(frozen=True, slots=True)
class Pool:
    start: float
    end: float
    level: float
    """Height of the flat water surface."""
    mud: bool = False
    """Thick mud instead of water."""

    def contains(self, x: float) -> bool:
        return self.start <= x <= self.end

    def depth(self, x: float, y: float) -> float:
        """How far ``(x, y)`` is under the surface (negative above it, or outside the pool)."""
        if not self.contains(x):
            return -1e9
        return self.level - y


def pool_at(pools: list[Pool], x: float) -> Pool | None:
    """The pool covering ``x``, if any."""
    for p in pools:
        if p.start <= x <= p.end:
            return p
    return None
