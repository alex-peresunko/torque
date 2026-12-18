"""Caverns: a zone with a rock roof over the track.

The roof hangs a few metres over the rolling floor, with jagged stalactites, and a cliff
rises from the cave mouth far into the sky: there is no way over, only through. Touching
the roof with the core ends the run like touching the ground, so a vehicle that flies or
bounces high has to come down before the cave.

Pure and deterministic: the cave of a zone depends only on the seed and the zone.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass

from torque.physics.terrain.features import Feature, stalactite
from torque.physics.terrain.noise import rng_for, value_noise

_CAVE_STREAM = 404
_WOBBLE_OCTAVE = 9

MOUTH_INSET_M = 9.0
"""The mouth is this far into the zone, past the fuel box at its entrance."""
CLIFF_M = 160.0
"""Height of the cliff over the mouth and exit, above the roof."""
GAP_M = 6.2
"""Clear height between the floor's hills and the roof at the first cave."""
GAP_SHRINK_M = 0.5
"""The gap shrinks this much per level of severity."""
MIN_GAP_M = 5.0
WOBBLE_M = 0.5
"""The roof waves up and down this much on its own."""
MIN_CLEAR_M = 3.7
"""No stalactite hangs lower than this above the floor's hills."""
SPACING_M = (6.0, 13.0)


@dataclass(frozen=True, slots=True)
class Cave:
    seed: int
    start: float
    """x of the mouth."""
    end: float
    """x of the exit."""
    gap: float
    """Mean clear height between the floor's hills and the roof."""
    stalactites: tuple[Feature, ...] = ()

    def contains(self, x: float) -> bool:
        return self.start <= x <= self.end

    def clearance(self, x: float) -> float:
        """Height of the roof above the floor's hills at ``x``."""
        wobble = WOBBLE_M * value_noise(self.seed, _WOBBLE_OCTAVE, x / 9.0)
        return self.gap + wobble - self.hang(x)

    def hang(self, x: float) -> float:
        """How far a stalactite hangs down at ``x`` (0 between them)."""
        fangs = self.stalactites
        if not fangs:
            return 0.0
        i = bisect.bisect_right([f.start for f in fangs], x) - 1
        if i < 0 or x >= fangs[i].end:
            return 0.0
        return fangs[i].height(x)

    def knot_xs(self, x0: float, x1: float) -> list[float]:
        """Mouth, exit and stalactite corners in [x0, x1], to keep the roof sharp."""
        xs = [x for x in (self.start, self.end) if x0 <= x <= x1]
        for fang in self.stalactites:
            if fang.end >= x0 and fang.start <= x1:
                xs += fang.knot_xs(x0, x1)
        return xs


def build_cave(seed: int, index: int, start: float, end: float, severity: float) -> Cave:
    """The cave of zone ``index``, spanning [start, end] of that zone."""
    rng = rng_for(seed, _CAVE_STREAM, index)
    mouth, exit_ = start + MOUTH_INSET_M, end - MOUTH_INSET_M
    gap = max(MIN_GAP_M, GAP_M - GAP_SHRINK_M * (severity - 1.0))
    longest = gap - WOBBLE_M - MIN_CLEAR_M
    fangs: list[Feature] = []
    x = mouth + rng.uniform(*SPACING_M) * 0.6
    while True:
        length = longest * rng.uniform(0.35, 1.0)
        fang = stalactite(rng, x, length)
        if fang.end > exit_ - 3.0:
            break
        fangs.append(fang)
        x = fang.end + rng.uniform(*SPACING_M) / min(1.6, severity**0.5)
    return Cave(seed, mouth, exit_, gap, tuple(fangs))
