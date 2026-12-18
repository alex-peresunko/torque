"""Storm clouds: dark clouds hanging over the track that throw lightning at anything high.

Some zones have storm clouds 5.5-8 m over the ground. Each cloud sways slowly and charges on
its own beat: it flickers for :data:`WARNING_S` and then strikes. A bolt hits the highest
part of the vehicle in the column under the cloud, down to :data:`REACH_M` below it; a
balloon it hits pops, and the shock drains the battery. A vehicle on the ground is well
below the reach, so storms only threaten those that float, bounce or fly high.

Pure and deterministic: clouds and their beats depend only on the seed, the zone and the
time, so replays reproduce every strike.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from torque.physics.terrain import TerrainGenerator
from torque.physics.terrain.noise import rng_for
from torque.physics.terrain.zones import ZoneKind
from torque.physics.vehicle import Vehicle

_STORM_STREAM = 505

BASE_M = (5.5, 8.0)
"""Height of a cloud's underside above the hills under it."""
HALF_WIDTH_M = (3.2, 4.6)
"""Half the width of a cloud, and of the column it strikes."""
REACH_M = 2.0
"""How far below its underside a cloud can strike."""
PERIOD_S = (4.5, 7.5)
"""Time between strikes of one cloud."""
WARNING_S = 1.1
"""The cloud flickers this long before it strikes."""
SWAY_M = 5.0
SWAY_RATE = 0.12
"""Clouds drift to and fro by up to ``SWAY_M`` at this angular rate (rad/s)."""
BALLOON_DRAIN = 0.2
"""Share of the battery a strike on a balloon burns."""
PART_DRAIN = 0.4
"""Share of the battery a strike on the frame burns."""
_WATCH_M = 30.0
"""Clouds this close to the vehicle are followed; their strikes are reported for effects."""


@dataclass(frozen=True, slots=True)
class StormCloud:
    zone_index: int
    x: float
    """Centre x at rest."""
    base: float
    """Height of the underside (world metres)."""
    half_width: float
    period: float
    phase: float
    """Seconds into its beat at time 0."""
    sway_phase: float

    def center_x(self, t: float) -> float:
        return self.x + SWAY_M * math.sin(SWAY_RATE * t + self.sway_phase)

    def beat(self, t: float) -> float:
        """Seconds since the last strike, in [0, period)."""
        return (t + self.phase) % self.period

    def charge(self, t: float) -> float:
        """0 while quiet, rising to 1 over the warning just before a strike."""
        left = self.period - self.beat(t)
        return max(0.0, 1.0 - left / WARNING_S)

    def strikes_between(self, t0: float, t1: float) -> bool:
        """Whether the cloud strikes in (t0, t1]."""
        return math.floor((t1 + self.phase) / self.period) > math.floor(
            (t0 + self.phase) / self.period
        )

    def in_reach(self, x: float, y: float, t: float) -> bool:
        return abs(x - self.center_x(t)) <= self.half_width and y >= self.base - REACH_M


class TargetKind(StrEnum):
    BALLOON = "balloon"
    PART = "part"
    GROUND = "ground"


@dataclass(frozen=True, slots=True)
class Strike:
    cloud: StormCloud
    time: float
    top: tuple[float, float]
    """Where the bolt leaves the cloud."""
    hit: tuple[float, float]
    """Where it lands."""
    target: TargetKind


class Storms:
    """The storm clouds of one track, created lazily zone by zone."""

    def __init__(self, generator: TerrainGenerator) -> None:
        self.generator = generator
        self._clouds: dict[int, tuple[StormCloud, ...]] = {}

    def clouds_between(self, x0: float, x1: float) -> list[StormCloud]:
        """Clouds whose resting centre is within [x0 - sway, x1 + sway]."""
        start = self.generator.config.start_pad_m
        margin = SWAY_M + HALF_WIDTH_M[1]
        if x1 + margin < start:
            return []
        zones = self.generator.plan.zones_between(max(x0 - margin, 0.0), x1 + margin)
        out = [c for z in zones for c in self._zone_clouds(z.index)]
        return [c for c in out if x0 - margin <= c.x <= x1 + margin]

    def step(self, t0: float, t1: float, vehicle: Vehicle) -> list[Strike]:
        """Strike whatever is in reach of the clouds that fire in (t0, t1]."""
        x = vehicle.position[0]
        strikes: list[Strike] = []
        for cloud in self.clouds_between(x - _WATCH_M, x + _WATCH_M):
            if cloud.strikes_between(t0, t1):
                strikes.append(self._strike(cloud, t1, vehicle))
        return strikes

    def _strike(self, cloud: StormCloud, t: float, vehicle: Vehicle) -> Strike:
        cx = cloud.center_x(t)
        candidates: list[tuple[float, float, TargetKind, int]] = []
        for balloon_id, (bx, by) in vehicle.balloon_tops().items():
            if cloud.in_reach(bx, by, t):
                candidates.append((by, bx, TargetKind.BALLOON, balloon_id))
        for px, py in vehicle.part_positions():
            if cloud.in_reach(px, py, t):
                candidates.append((py, px, TargetKind.PART, -1))
        if not candidates:
            ground = self.generator.height(cx)
            return Strike(cloud, t, (cx, cloud.base), (cx, ground), TargetKind.GROUND)
        y, hx, kind, balloon_id = max(candidates, key=lambda c: c[0])
        if kind is TargetKind.BALLOON:
            vehicle.pop_balloon(balloon_id)
            vehicle.drain(BALLOON_DRAIN)
        else:
            vehicle.drain(PART_DRAIN)
        return Strike(cloud, t, (hx, cloud.base), (hx, y), kind)

    def _zone_clouds(self, index: int) -> tuple[StormCloud, ...]:
        clouds = self._clouds.get(index)
        if clouds is None:
            clouds = self._build(index)
            self._clouds[index] = clouds
        return clouds

    def _build(self, index: int) -> tuple[StormCloud, ...]:
        gen = self.generator
        zone = gen.plan.zone(index)
        if index < 2 or zone.kind in (ZoneKind.MEADOW, ZoneKind.CAVE):
            return ()
        if gen.config.amplitude_scale == 0.0:
            return ()
        rng = rng_for(gen.seed, _STORM_STREAM, index)
        stormy = index == 2 or rng.random() < min(0.75, 0.3 + 0.07 * zone.level)
        if not stormy:
            return ()
        count = 1 if index == 2 else rng.choice((1, 2, 2, 3))
        span = (zone.end - zone.start) / count
        clouds: list[StormCloud] = []
        for k in range(count):
            x = zone.start + span * (k + rng.uniform(0.3, 0.7))
            base = gen.hill_height(x) + rng.uniform(*BASE_M)
            half_width = rng.uniform(*HALF_WIDTH_M)
            period = rng.uniform(*PERIOD_S)
            phase = rng.uniform(0.0, period)
            sway = rng.uniform(0.0, math.tau)
            clouds.append(StormCloud(index, x, base, half_width, period, phase, sway))
        return tuple(clouds)
