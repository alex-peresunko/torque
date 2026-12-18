"""The Gauntlet: a zone of moving obstacles (seesaws, collapsing bridges, wrecking balls and
crushers), laid out along the track.

This module only plans them: where each one stands and how it moves. They are pure data,
derived from the seed and the zone, so the same track always has the same obstacles moving
in the same rhythm. :mod:`torque.physics.obstacles` builds and drives their bodies.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import StrEnum

from torque.physics.terrain.features import Feature, FeatureKind
from torque.physics.terrain.noise import rng_for

_GAUNTLET_STREAM = 505
CHASM_DEPTH_M = 6.0
_WALL_M = 0.08


class ObstacleKind(StrEnum):
    SEESAW = "seesaw"
    """A long plank on a pivot: drive up it and it tips you down the far side."""
    BRIDGE = "bridge"
    """Planks over a chasm that drop soon after anything touches them."""
    PENDULUM = "pendulum"
    """A spiked ball swinging across the track from a tall gantry."""
    CRUSHER = "crusher"
    """A stone block on an endless shaft that rises and slams down: pass under it in time."""


@dataclass(frozen=True, slots=True)
class Obstacle:
    kind: ObstacleKind
    start: float
    """Left end of the stretch the obstacle needs."""
    end: float
    x: float
    """Its centre: the pivot, the gantry, the shaft; the bridge's middle."""
    size: float
    """Plank length, chasm width, chain length or block width (m)."""
    period: float = 0.0
    """One swing or one crush cycle (s)."""
    phase: float = 0.0
    """Where in its cycle it is at time zero, 0-1."""
    amount: float = 0.0
    """Seesaw tilt, swing amplitude (radians); crusher clearance (m); bridge delay (s)."""


def build_gauntlet(
    seed: int, index: int, start: float, end: float, severity: float, *, margin: float
) -> tuple[tuple[Feature, ...], tuple[Obstacle, ...]]:
    """The chasms (terrain features) and the obstacles of Gauntlet zone ``index``."""
    rng = rng_for(seed, _GAUNTLET_STREAM, index)
    kinds = list(ObstacleKind)
    rng.shuffle(kinds)  # every kind once, in a random order, then at random
    features: list[Feature] = []
    obstacles: list[Obstacle] = []
    x = start + margin + 4.0
    limit = end - margin
    while True:
        kind = kinds.pop() if kinds else rng.choice(list(ObstacleKind))
        made = _BUILDERS[kind](rng, x, severity)
        if made.end > limit:
            if kinds:
                continue  # a shorter one of the first round may still fit
            break
        obstacles.append(made)
        if kind is ObstacleKind.BRIDGE:
            features.append(_chasm(made.start, made.size))
        x = made.end + rng.uniform(9.0, 15.0) / min(1.5, math.sqrt(severity))
    return tuple(features), tuple(obstacles)


def _chasm(x0: float, width: float) -> Feature:
    d = CHASM_DEPTH_M
    knots = [(0.0, 0.0), (_WALL_M, -d), (_WALL_M + width, -d), (2 * _WALL_M + width, 0.0)]
    return Feature(FeatureKind.CHASM, tuple((x0 + dx, h) for dx, h in knots))


def _seesaw(rng: random.Random, x0: float, severity: float) -> Obstacle:
    length = min(11.0, rng.uniform(6.5, 8.0) + 0.8 * (severity - 1.0))
    tilt = math.radians(rng.uniform(11.0, 15.0))
    return Obstacle(ObstacleKind.SEESAW, x0, x0 + length, x0 + length / 2, length, amount=tilt)


def _bridge(rng: random.Random, x0: float, severity: float) -> Obstacle:
    width = min(16.0, rng.uniform(7.0, 10.0) * severity**0.5)
    delay = max(0.7, 1.3 - 0.2 * (severity - 1.0))
    full = width + 2 * _WALL_M
    return Obstacle(ObstacleKind.BRIDGE, x0, x0 + full, x0 + full / 2, width, amount=delay)


def _pendulum(rng: random.Random, x0: float, severity: float) -> Obstacle:
    chain = rng.uniform(5.5, 6.5)
    swing = math.radians(min(85.0, rng.uniform(70.0, 78.0) + 4.0 * (severity - 1.0)))
    period = max(4.0, rng.uniform(5.5, 6.5) - 0.3 * (severity - 1.0))
    reach = chain * math.sin(swing) + 1.0
    return Obstacle(
        ObstacleKind.PENDULUM,
        x0,
        x0 + 2 * reach,
        x0 + reach,
        chain,
        period,
        rng.random(),
        swing,
    )


def _crusher(rng: random.Random, x0: float, severity: float) -> Obstacle:
    width = rng.uniform(2.2, 3.0)
    clear = max(2.6, rng.uniform(3.6, 4.4) - 0.3 * (severity - 1.0))
    period = max(2.8, rng.uniform(3.6, 4.4) - 0.3 * (severity - 1.0))
    return Obstacle(
        ObstacleKind.CRUSHER,
        x0,
        x0 + width + 2.0,
        x0 + 1.0 + width / 2,
        width,
        period,
        rng.random(),
        clear,
    )


_BUILDERS = {
    ObstacleKind.SEESAW: _seesaw,
    ObstacleKind.BRIDGE: _bridge,
    ObstacleKind.PENDULUM: _pendulum,
    ObstacleKind.CRUSHER: _crusher,
}


# ---- how the moving ones move -------------------------------------------------------------

DROP_AT = 0.45
"""Share of a crusher's cycle it waits at the top before dropping."""
_DROP_S = 0.07
_DOWN_S = 0.2
"""Shares of the cycle it takes to drop, and stays down."""


def swing(o: Obstacle, t: float) -> tuple[float, float]:
    """A pendulum's angle from straight down (radians) and its rate of change at ``t``."""
    w = math.tau / o.period
    arg = w * t + math.tau * o.phase
    return o.amount * math.sin(arg), o.amount * w * math.cos(arg)


def lift(o: Obstacle, t: float) -> tuple[float, float]:
    """A crusher's height over its lowest point (m) and its vertical speed at ``t``.

    It waits at the top, drops hard, stays down a moment, then rises slowly."""
    s = (t / o.period + o.phase) % 1.0
    top = o.amount
    if s < DROP_AT:
        return top, 0.0
    if s < DROP_AT + _DROP_S:
        u = (s - DROP_AT) / _DROP_S
        return top * (1.0 - u * u), -2.0 * top * u / (_DROP_S * o.period)
    down_end = DROP_AT + _DROP_S + _DOWN_S
    if s < down_end:
        return 0.0, 0.0
    u = (s - down_end) / (1.0 - down_end)
    rise = 1.0 - down_end
    return top * u * u * (3 - 2 * u), top * 6 * u * (1 - u) / (rise * o.period)


def warning(o: Obstacle, t: float) -> bool:
    """True in the moment before a crusher drops (its lamp flashes)."""
    s = (t / o.period + o.phase) % 1.0
    return DROP_AT - 0.12 <= s < DROP_AT + _DROP_S
