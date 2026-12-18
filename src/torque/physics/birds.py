"""Birds: flocks that fly to and fro over the track and burst any balloon they touch.

Some zones have a flock 3-8 m over the ground. It sweeps back and forth over a stretch of
track in a loose V, each bird bobbing on its own. A bird that touches a balloon bursts it;
birds never touch anything else. Low flocks reach the balloons of a car that only uses them
to lighten itself, so balloons are a risk wherever birds fly.

Pure and deterministic: flocks depend only on the seed and the zone, and where a bird is
depends only on the time, so replays reproduce every burst.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from torque.physics.terrain import TerrainGenerator
from torque.physics.terrain.noise import rng_for
from torque.physics.terrain.zones import ZoneKind
from torque.physics.vehicle import Vehicle

_BIRD_STREAM = 606

HEIGHT_M = (3.2, 8.0)
"""How high a flock flies over the hills."""
SPAN_M = (8.0, 14.0)
"""Half the stretch of track a flock sweeps over."""
SPEED = (3.5, 5.5)
"""Flying speed (m/s) at the middle of a sweep."""
BIRDS = (3, 6)
BOB_M = 0.35
HIT_M = 0.55
"""A bird this close to a balloon's centre bursts it (balloon radius plus the bird)."""
_WATCH_M = 30.0


@dataclass(frozen=True, slots=True)
class Flock:
    zone_index: int
    x: float
    """Middle of the sweep."""
    height: float
    """Height over the hills."""
    span: float
    rate: float
    """Angular rate of the sweep (rad/s): speed / span."""
    phase: float
    count: int

    def center_x(self, t: float) -> float:
        return self.x + self.span * math.sin(self.rate * t + self.phase)

    def heading(self, t: float) -> float:
        """+1 while flying right, -1 while flying left."""
        return 1.0 if math.cos(self.rate * t + self.phase) >= 0.0 else -1.0

    def birds(self, t: float, hill: float) -> list[tuple[float, float]]:
        """Where each bird is, over hills at height ``hill`` under the flock."""
        cx = self.center_x(t)
        back = -self.heading(t)
        out: list[tuple[float, float]] = []
        for i in range(self.count):
            rank = (i + 1) // 2
            side = 1.0 if i % 2 else -1.0
            x = cx + back * rank * 0.9
            y = hill + self.height + side * rank * 0.45 + BOB_M * math.sin(2.1 * t + i * 1.7)
            out.append((x, y))
        return out


@dataclass(frozen=True, slots=True)
class Peck:
    """A bird burst a balloon."""

    balloon_id: int
    at: tuple[float, float]


class Birds:
    """The flocks of one track, created lazily zone by zone."""

    def __init__(self, generator: TerrainGenerator) -> None:
        self.generator = generator
        self._flocks: dict[int, tuple[Flock, ...]] = {}

    def flocks_between(self, x0: float, x1: float) -> list[Flock]:
        """Flocks whose sweep can reach into [x0, x1]."""
        start = self.generator.config.start_pad_m
        margin = SPAN_M[1] + BIRDS[1]
        if x1 + margin < start:
            return []
        zones = self.generator.plan.zones_between(max(x0 - margin, 0.0), x1 + margin)
        out = [f for z in zones for f in self._zone_flocks(z.index)]
        return [f for f in out if x0 - margin <= f.x <= x1 + margin]

    def positions(self, flock: Flock, t: float) -> list[tuple[float, float]]:
        return flock.birds(t, self.generator.hill_height(flock.center_x(t)))

    def step(self, t: float, vehicle: Vehicle) -> list[Peck]:
        """Burst every balloon a bird touches at time ``t``."""
        if not vehicle.balloons:
            return []
        x = vehicle.position[0]
        flocks = self.flocks_between(x - _WATCH_M, x + _WATCH_M)
        if not flocks:
            return []
        tops = vehicle.balloon_tops()
        pecks: list[Peck] = []
        for flock in flocks:
            for bx, by in self.positions(flock, t):
                for balloon_id, (px, py) in list(tops.items()):
                    if math.hypot(px - bx, py - by) <= HIT_M:
                        vehicle.pop_balloon(balloon_id)
                        del tops[balloon_id]
                        pecks.append(Peck(balloon_id, (px, py)))
        return pecks

    def _zone_flocks(self, index: int) -> tuple[Flock, ...]:
        flocks = self._flocks.get(index)
        if flocks is None:
            flocks = self._build(index)
            self._flocks[index] = flocks
        return flocks

    def _build(self, index: int) -> tuple[Flock, ...]:
        gen = self.generator
        zone = gen.plan.zone(index)
        if index < 1 or zone.kind is ZoneKind.CAVE or gen.config.amplitude_scale == 0.0:
            return ()
        rng = rng_for(gen.seed, _BIRD_STREAM, index)
        chance = 0.5 if zone.kind is ZoneKind.MEADOW else min(0.7, 0.3 + 0.05 * zone.level)
        if index != 1 and rng.random() >= chance:
            return ()
        span = rng.uniform(*SPAN_M)
        lo, hi = zone.start + span + 4.0, zone.end - span - 4.0
        x = rng.uniform(lo, hi) if hi > lo else 0.5 * (zone.start + zone.end)
        speed = rng.uniform(*SPEED)
        return (
            Flock(
                index,
                x,
                rng.uniform(*HEIGHT_M),
                span,
                speed / span,
                rng.uniform(0.0, math.tau),
                rng.randint(*BIRDS),
            ),
        )
