"""Stunts spotted in a run: big air, flips and wheelies. Read-only: it never changes the physics.

Call :meth:`TrickTracker.step` after every physics step. :meth:`TrickTracker.observe` holds the
rules and takes plain values, so they can be tested without a simulation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum

import pymunk

from torque.physics.vehicle import Vehicle

MIN_AIR_S = 0.8
"""Shortest time off the ground that counts as big air."""
MIN_WHEELIE_M = 5.0
"""Shortest wheelie that counts."""
FLIP_SLACK_RAD = math.radians(40.0)
"""A flip may land this far short of a full turn and still count."""
TOUCH_GRACE_S = 0.12
"""Brief touches and lifts shorter than this don't break a jump or a wheelie."""
WHEELIE_MIN_SPEED = 1.0


class TrickKind(StrEnum):
    AIR = "air"
    BACKFLIP = "backflip"
    FRONTFLIP = "frontflip"
    WHEELIE = "wheelie"


@dataclass(frozen=True, slots=True)
class Trick:
    kind: TrickKind
    amount: float
    """Seconds of air, number of flips, or metres of wheelie."""


@dataclass(slots=True)
class TrickStats:
    """The best of each kind of trick in one run."""

    best_air_s: float = 0.0
    flips: int = 0
    best_wheelie_m: float = 0.0
    count: int = 0

    def add(self, trick: Trick) -> None:
        self.count += 1
        match trick.kind:
            case TrickKind.AIR:
                self.best_air_s = max(self.best_air_s, trick.amount)
            case TrickKind.BACKFLIP | TrickKind.FRONTFLIP:
                self.flips += round(trick.amount)
            case TrickKind.WHEELIE:
                self.best_wheelie_m = max(self.best_wheelie_m, trick.amount)


@dataclass(slots=True)
class TrickTracker:
    vehicle: Vehicle | None = None
    stats: TrickStats = field(default_factory=TrickStats)
    _since_touch: float = 0.0
    _turn: float = 0.0
    _angle: float | None = None
    _frame: pymunk.Body | None = None
    _wheelie_m: float = 0.0
    _wheelie_gap: float = 0.0
    _wheelie_x: float | None = None

    def step(self, dt: float) -> list[Trick]:
        """Look at the vehicle after a physics step; returns the tricks just finished."""
        vehicle = self.vehicle
        assert vehicle is not None, "step() reads a vehicle; observe() takes plain values"
        wheels = [w for w in vehicle.wheels.values() if not w.detached]
        touching = {w.wheel_id for w in wheels if _touching(w.body)}
        wheel_bodies = {id(w.body) for w in vehicle.wheels.values()}
        other = any(_touching(b) for b in _frame_bodies(vehicle) if id(b) not in wheel_bodies)
        other = other or vehicle.in_water()  # floating is not flying
        vx = vehicle.velocity[0]
        front = None
        if len(wheels) >= 2 and abs(vx) >= WHEELIE_MIN_SPEED:
            pick = max if vx > 0 else min
            front = pick(wheels, key=lambda w: w.body.position.x).wheel_id
        return self.observe(
            dt,
            touching_wheels=touching,
            other_touching=other,
            frame_angle=self._frame_angle(vehicle),
            x=vehicle.position[0],
            front_wheel=front,
            heading=1.0 if vx >= 0.0 else -1.0,
        )

    def observe(
        self,
        dt: float,
        *,
        touching_wheels: set[int],
        other_touching: bool,
        frame_angle: float | None,
        x: float,
        front_wheel: int | None,
        heading: float = 1.0,
    ) -> list[Trick]:
        """Advance by one step of ``dt``. ``front_wheel`` is the leading wheel while there are
        two or more wheels and the vehicle moves, else None; ``heading`` is +1 driving right."""
        done: list[Trick] = []
        grounded = bool(touching_wheels) or other_touching

        # ---- air and flips: from the last touch to the next one
        if frame_angle is not None and self._angle is not None:
            self._turn += frame_angle - self._angle
        self._angle = frame_angle
        if grounded:
            if self._since_touch >= MIN_AIR_S:
                done.append(Trick(TrickKind.AIR, self._since_touch))
            flips = math.floor((abs(self._turn) + FLIP_SLACK_RAD) / math.tau)
            if flips and self._since_touch >= TOUCH_GRACE_S:
                # counter-clockwise is nose-up when driving right: a backflip
                back = self._turn * heading > 0
                done.append(Trick(TrickKind.BACKFLIP if back else TrickKind.FRONTFLIP, flips))
            self._since_touch = 0.0
            self._turn = 0.0
        else:
            self._since_touch += dt

        # ---- wheelie: the leading wheel up, the others driving, nothing else down
        rolling = touching_wheels - {front_wheel}
        up = (
            front_wheel is not None
            and front_wheel not in touching_wheels
            and bool(rolling)
            and not other_touching
        )
        if up:
            if self._wheelie_x is not None:
                self._wheelie_m += abs(x - self._wheelie_x)
            self._wheelie_x = x
            self._wheelie_gap = 0.0
        elif self._wheelie_x is not None:
            self._wheelie_gap += dt
            if self._wheelie_gap >= TOUCH_GRACE_S:
                if self._wheelie_m >= MIN_WHEELIE_M:
                    done.append(Trick(TrickKind.WHEELIE, self._wheelie_m))
                self._wheelie_m = 0.0
                self._wheelie_x = None

        for trick in done:
            self.stats.add(trick)
        return done

    def _frame_angle(self, vehicle: Vehicle) -> float | None:
        """Angle of the heaviest intact rigid link: how the frame is turned."""
        frame = self._frame
        if frame is None or not _is_intact(vehicle, frame):
            links = [lk for lk in vehicle.links.values() if lk.body is not None and not lk.broken]
            heaviest = max(links, key=lambda lk: lk.body.mass if lk.body else 0.0, default=None)
            self._frame = frame = heaviest.body if heaviest is not None else None
            self._angle = None  # a new reference: don't count the jump between bodies
        return frame.angle if frame is not None else None


def _is_intact(vehicle: Vehicle, body: pymunk.Body) -> bool:
    return any(lk.body is body and not lk.broken for lk in vehicle.links.values())


def _frame_bodies(vehicle: Vehicle) -> list[pymunk.Body]:
    bodies = [n.body for n in vehicle.nodes.values()]
    bodies += [lk.body for lk in vehicle.links.values() if lk.body is not None and not lk.broken]
    return bodies


def _touching(body: pymunk.Body) -> bool:
    """True if the body rests on something: a vehicle only ever collides with the terrain."""
    found: list[bool] = []
    body.each_arbiter(lambda _arbiter: found.append(True))
    return bool(found)
