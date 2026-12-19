"""Wind and air: a headwind that grows with height, and air that thins with height.

Every zone gets a wind level from the seed (the opening Meadow is calm). The wind always
blows against the direction of travel, gusts over time, and has a vertical part: updrafts
and downdrafts. Near the ground only a share of it reaches the vehicle, so ordinary
driving barely feels it, while anything floating or flying high is pushed about, harder
the higher it goes.

The air also thins with height: wings lose their lift between ``LIFT_FULL_M`` and
``LIFT_GONE_M`` above the ground, so every wing has a ceiling.

Pure and deterministic: it depends only on the seed, the zone plan, x, height and time, so
replays reproduce it exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from torque.physics.terrain.noise import rng_for, smoothstep
from torque.physics.terrain.zones import Zone, ZoneKind, ZonePlan

_WIND_STREAM = 303

GROUND_SHARE = 0.3
"""Share of the wind felt right at the ground."""
FULL_AT_M = 10.0
"""Height above the ground where the zone's full wind blows."""
HIGH_AT_M = 55.0
"""Height where the wind stops growing."""
HIGH_BOOST = 1.5
"""Extra share of wind high up: it grows evenly from ``FULL_AT_M`` to 2.5x at
``HIGH_AT_M``."""
BLEND_M = 20.0
"""The wind changes between neighbouring zones over this distance."""
VERTICAL_SHARE = 0.3
"""Updrafts and downdrafts reach this share of the horizontal wind."""
PUSH_K = 0.5
"""Wind push on a bare part, per metre of its size: ``PUSH_K * size * |w| * w`` (N)."""
DRAG_K = 0.12
"""Drag on a bare part moving through the air, per metre of its size:
``-DRAG_K * size * |v| * v`` (N). Lower than ``PUSH_K`` because a vehicle's parts shelter
one another; it barely slows driving but caps how fast anything can fly."""
LIFT_FULL_M = 15.0
"""Wings have their full lift up to this height above the ground."""
LIFT_GONE_M = 40.0
"""Height above the ground where the air is too thin for any lift."""


class WindLevel(StrEnum):
    CALM = "calm"
    BREEZE = "breeze"
    GALE = "gale"

    @property
    def speed(self) -> float:
        """Mean headwind (m/s) at full height, before the zone's severity."""
        return _SPEEDS[self]

    @property
    def display_name(self) -> str:
        return _TITLES[self]


_SPEEDS = {WindLevel.CALM: 0.0, WindLevel.BREEZE: 5.0, WindLevel.GALE: 9.0}
_TITLES = {WindLevel.CALM: "Calm", WindLevel.BREEZE: "Breezy", WindLevel.GALE: "Gale"}


def zone_wind(seed: int, zone: Zone) -> WindLevel:
    """The wind level of a zone: calm at the start and in caves, breezy in rests, often a
    gale later."""
    if zone.index == 0:
        return WindLevel.CALM
    if zone.kind is ZoneKind.CAVE:
        return WindLevel.CALM  # sheltered under the rock
    if zone.kind is ZoneKind.MEADOW:
        return WindLevel.BREEZE
    if zone.index == 1:
        return WindLevel.BREEZE  # the first hard zone teaches the wind gently
    rng = rng_for(seed, _WIND_STREAM, zone.index)
    return WindLevel.GALE if rng.random() < 0.55 else WindLevel.BREEZE


def zone_speed(seed: int, zone: Zone) -> float:
    """Mean headwind (m/s) of a zone: its level, a bit stronger on harder zones."""
    level = zone_wind(seed, zone)
    return level.speed * min(1.4, math.sqrt(zone.severity))


def height_share(height: float) -> float:
    """How much of the zone's wind reaches a point ``height`` metres above the ground."""
    up = GROUND_SHARE + (1.0 - GROUND_SHARE) * smoothstep(max(0.0, height) / FULL_AT_M)
    high = min(1.0, max(0.0, (height - FULL_AT_M) / (HIGH_AT_M - FULL_AT_M)))
    return up + HIGH_BOOST * high


def lift_share(height: float) -> float:
    """How much of a wing's lift is left ``height`` metres above the ground."""
    return 1.0 - smoothstep((height - LIFT_FULL_M) / (LIFT_GONE_M - LIFT_FULL_M))


@dataclass(frozen=True, slots=True)
class AirFlow:
    """The wind around the vehicle during one step."""

    wx: float = 0.0
    wy: float = 0.0
    """Wind velocity (m/s) at full height."""
    ground: float = 0.0
    """Ground height under the vehicle; the wind fades toward it."""

    def at(self, y: float) -> tuple[float, float]:
        """Wind velocity at height ``y`` (world metres)."""
        share = height_share(y - self.ground)
        return self.wx * share, self.wy * share

    def lift_at(self, y: float) -> float:
        """Share of a wing's lift left at height ``y`` (world metres)."""
        return lift_share(y - self.ground)


STILL_AIR = AirFlow()


class Wind:
    """The wind field of one track."""

    def __init__(self, seed: int, plan: ZonePlan) -> None:
        self.seed = seed
        self.plan = plan
        rng = rng_for(seed, _WIND_STREAM, -1)
        self._phases = [rng.uniform(0.0, math.tau) for _ in range(6)]

    def level_at(self, x: float) -> WindLevel:
        return zone_wind(self.seed, self.plan.zone_at(x))

    def mean_speed(self, x: float) -> float:
        """Mean headwind (m/s) at full height at ``x``, blended across zone boundaries."""
        zone = self.plan.zone_at(x)
        speed = zone_speed(self.seed, zone)
        half = BLEND_M / 2
        if zone.index > 0 and x < zone.start + half:
            prev = zone_speed(self.seed, self.plan.zone(zone.index - 1))
            return prev + (speed - prev) * smoothstep((x - zone.start + half) / BLEND_M)
        if x > zone.end - half:
            nxt = zone_speed(self.seed, self.plan.zone(zone.index + 1))
            return speed + (nxt - speed) * smoothstep((x - zone.end + half) / BLEND_M)
        return speed

    def gust(self, t: float) -> float:
        """Gust factor over time, between about 0.45 and 1.55."""
        p = self._phases
        return (
            1.0
            + 0.28 * math.sin(0.45 * t + p[0])
            + 0.17 * math.sin(1.3 * t + p[1])
            + 0.1 * math.sin(3.1 * t + p[2])
        )

    def lift(self, t: float) -> float:
        """Updraft (+) or downdraft (-) as a share of the horizontal wind, in [-1, 1]."""
        p = self._phases
        return 0.6 * math.sin(0.7 * t + p[3]) + 0.4 * math.sin(1.9 * t + p[4])

    def flow(self, x: float, ground: float, t: float) -> AirFlow:
        """The wind at ``x`` and time ``t`` over ground at height ``ground``."""
        speed = self.mean_speed(x) * self.gust(t)
        return AirFlow(-speed, speed * VERTICAL_SHARE * self.lift(t), ground)
