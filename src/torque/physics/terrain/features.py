"""Discrete terrain features: steps, mesas, ditches, gaps, kickers and rock fields.

Every feature is a piecewise-linear height offset that starts and ends at zero, so it can be
added on top of the rolling noise anywhere without creating a seam. Knot positions are
absolute x in metres; the chunk builder samples exactly at the knots, so walls stay sharp.

Builders take a ``severity`` (1 = first appearance, growing with each zone) and a seeded RNG.
"""

from __future__ import annotations

import bisect
import itertools
import math
import random
from dataclasses import dataclass, field
from enum import StrEnum


class FeatureKind(StrEnum):
    MESA = "mesa"
    """Step up, flat top, step down."""
    SUNKEN = "sunken"
    """Drop down a ledge, flat floor, climb a step back up."""
    DITCH = "ditch"
    """Sloped-sided trench to drive through."""
    GAP = "gap"
    """Deep, sheer-walled slot: bridge it with a long wheelbase or jump it."""
    KICKER = "kicker"
    """Ramp up, then a sheer drop: a jump."""
    ROCKS = "rocks"
    """A field of jagged rocks."""
    ICE = "ice"
    """A sheet of ice over the ground: no height of its own, almost no grip."""
    MUD = "mud"
    """A shallow pit full of thick mud that drags on everything in it."""
    CHASM = "chasm"
    """A deep, sheer-walled chasm under a Gauntlet's collapsing bridge."""
    POOL = "pool"
    """A wide basin full of water: float across it, jump it or wade through quickly."""
    STALACTITE = "stalactite"
    """A rock fang hanging from a cave roof; its height is how far it hangs down."""


Knot = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Feature:
    kind: FeatureKind
    knots: tuple[Knot, ...]
    _xs: tuple[float, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if len(self.knots) < 2 or self.knots[0][1] != 0.0 or self.knots[-1][1] != 0.0:
            raise ValueError("a feature must start and end at zero height")
        xs = tuple(k[0] for k in self.knots)
        if any(b < a for a, b in itertools.pairwise(xs)):
            raise ValueError("feature knots must be sorted by x")
        object.__setattr__(self, "_xs", xs)

    @property
    def start(self) -> float:
        return self.knots[0][0]

    @property
    def end(self) -> float:
        return self.knots[-1][0]

    def height(self, x: float) -> float:
        if x <= self.start or x >= self.end:
            return 0.0
        i = bisect.bisect_right(self._xs, x)
        (x0, h0), (x1, h1) = self.knots[i - 1], self.knots[i]
        if x1 == x0:
            return h1
        return h0 + (h1 - h0) * (x - x0) / (x1 - x0)

    def knot_xs(self, x0: float, x1: float) -> list[float]:
        lo = bisect.bisect_left(self._xs, x0)
        hi = bisect.bisect_right(self._xs, x1)
        return list(self._xs[lo:hi])


def _run(height: float, angle_deg: float) -> float:
    """Horizontal run of a wall of ``height`` at ``angle_deg`` from horizontal."""
    return abs(height) / math.tan(math.radians(angle_deg))


def _shift(x0: float, rel: list[Knot]) -> tuple[Knot, ...]:
    return tuple((x0 + dx, h) for dx, h in rel)


# ---- builders ------------------------------------------------------------------------------


def _climb_angle(rng: random.Random, severity: float) -> float:
    """Angle of a face you must drive up: gentle at first, near-sheer late in the track."""
    return min(80.0, 32.0 + 14.0 * (severity - 1.0) + rng.uniform(-4.0, 6.0))


def mesa(rng: random.Random, x0: float, severity: float) -> Feature:
    h = rng.uniform(0.22, 0.34) * severity
    top = rng.uniform(2.5, 6.0)
    up = _run(h, _climb_angle(rng, severity))
    down = _run(h, rng.uniform(70, 85))
    rel = [(0.0, 0.0), (up, h), (up + top, h), (up + top + down, 0.0)]
    return Feature(FeatureKind.MESA, _shift(x0, rel))


def sunken(rng: random.Random, x0: float, severity: float) -> Feature:
    d = rng.uniform(0.25, 0.38) * severity
    floor = rng.uniform(3.0, 6.5)
    down = _run(d, rng.uniform(70, 85))
    up = _run(d, _climb_angle(rng, severity))
    rel = [(0.0, 0.0), (down, -d), (down + floor, -d), (down + floor + up, 0.0)]
    return Feature(FeatureKind.SUNKEN, _shift(x0, rel))


def ditch(rng: random.Random, x0: float, severity: float) -> Feature:
    d = min(2.5, rng.uniform(0.6, 1.0) * severity)
    down = _run(d, min(65.0, 30.0 + 10.0 * severity + rng.uniform(-3, 3)))
    up = _run(d, min(60.0, _climb_angle(rng, severity) - 4.0))
    floor = rng.uniform(0.6, 2.0)
    rel = [(0.0, 0.0), (down, -d), (down + floor, -d), (down + floor + up, 0.0)]
    return Feature(FeatureKind.DITCH, _shift(x0, rel))


def gap(rng: random.Random, x0: float, severity: float) -> Feature:
    width = min(3.6, rng.uniform(1.2, 1.6) * severity)
    depth = 4.0
    wall = 0.08
    rel = [(0.0, 0.0), (wall, -depth), (wall + width, -depth), (2 * wall + width, 0.0)]
    return Feature(FeatureKind.GAP, _shift(x0, rel))


def kicker(rng: random.Random, x0: float, severity: float) -> Feature:
    h = min(2.6, rng.uniform(0.55, 0.8) * severity)
    ramp = _run(h, rng.uniform(14, 22))
    lip = rng.uniform(0.3, 0.8)
    drop = 0.1
    rel = [(0.0, 0.0), (ramp, h), (ramp + lip, h), (ramp + lip + drop, 0.0)]
    return Feature(FeatureKind.KICKER, _shift(x0, rel))


def rocks(rng: random.Random, x0: float, severity: float) -> Feature:
    length = rng.uniform(6.0, 12.0) + 2.0 * severity
    peak = min(0.9, 0.16 * severity + 0.06)
    rel: list[Knot] = [(0.0, 0.0)]
    x = rng.uniform(0.0, 0.3)
    while x < length:
        w = rng.uniform(0.35, 1.1)
        h = rng.uniform(0.45, 1.0) * peak
        lean = rng.uniform(0.25, 0.65)
        rel += [
            (x, 0.0),
            (x + w * lean * 0.5, h * rng.uniform(0.55, 0.85)),
            (x + w * lean, h),
            (x + w * (lean + (1 - lean) * 0.6), h * rng.uniform(0.6, 0.9)),
            (x + w, 0.0),
        ]
        x += w + rng.uniform(0.0, 0.45)
    rel.append((x, 0.0))
    # merge duplicated x positions (touching rocks) by keeping the first knot
    clean: list[Knot] = []
    for k in rel:
        if clean and k[0] <= clean[-1][0]:
            continue
        clean.append(k)
    return Feature(FeatureKind.ROCKS, _shift(x0, clean))


def ice(rng: random.Random, x0: float, severity: float) -> Feature:
    """A flat ice sheet; it gets longer as the track goes on."""
    length = rng.uniform(14.0, 26.0) * severity**0.5
    return Feature(FeatureKind.ICE, _shift(x0, [(0.0, 0.0), (length, 0.0)]))


def mud(rng: random.Random, x0: float, severity: float) -> Feature:
    """A pit with soft edges; the bog fills it to the brim."""
    d = min(1.0, rng.uniform(0.45, 0.65) + 0.15 * (severity - 1.0))
    floor = min(22.0, rng.uniform(5.0, 9.0) * severity**0.7)
    edge = _run(d, rng.uniform(20, 28))
    rel = [
        (0.0, 0.0),
        (edge, -d),
        (edge + floor * 0.4, -d * rng.uniform(0.8, 1.0)),
        (edge + floor, -d),
        (2 * edge + floor, 0.0),
    ]
    return Feature(FeatureKind.MUD, _shift(x0, rel))


def pool(rng: random.Random, x0: float, severity: float) -> Feature:
    """A basin with sloping banks; the river fills it nearly to the brim."""
    d = min(4.5, rng.uniform(1.6, 2.2) + 0.8 * (severity - 1.0))
    floor = min(24.0, rng.uniform(4.0, 7.0) * severity**0.8)
    down = _run(d, rng.uniform(30, 40))
    up = _run(d, rng.uniform(19, 26))
    rel = [
        (0.0, 0.0),
        (down * 0.5, -d * 0.62),
        (down, -d),
        (down + floor, -d),
        (down + floor + up * 0.5, -d * 0.55),
        (down + floor + up, 0.0),
    ]
    return Feature(FeatureKind.POOL, _shift(x0, rel))


def stalactite(rng: random.Random, x0: float, length: float) -> Feature:
    """A jagged fang ``length`` metres long, hanging down from the roof at ``x0``."""
    width = rng.uniform(1.0, 1.6) + 0.6 * length
    tip = rng.uniform(0.4, 0.6)
    rel = [
        (0.0, 0.0),
        (width * tip * 0.45, length * rng.uniform(0.3, 0.45)),
        (width * tip, length),
        (width * (tip + (1 - tip) * 0.5), length * rng.uniform(0.35, 0.55)),
        (width, 0.0),
    ]
    return Feature(FeatureKind.STALACTITE, _shift(x0, rel))


BUILDERS = {
    FeatureKind.MESA: mesa,
    FeatureKind.SUNKEN: sunken,
    FeatureKind.DITCH: ditch,
    FeatureKind.GAP: gap,
    FeatureKind.KICKER: kicker,
    FeatureKind.ROCKS: rocks,
    FeatureKind.POOL: pool,
    FeatureKind.ICE: ice,
    FeatureKind.MUD: mud,
}
