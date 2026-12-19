"""Turns what happens in a run into sound: engine, thrusters, actuators, impacts, breaks, endings.

Call :meth:`RunSounds.update` once per frame. It only reads the session's state, apart from
draining the impacts the session queues up for it.
"""

from __future__ import annotations

import math

from torque.game.audio.engine import EngineVoice
from torque.game.audio.mixer import Audio
from torque.physics.obstacles import Clatter
from torque.physics.session import EndReason, RunSession
from torque.physics.storms import Strike
from torque.physics.terrain.gauntlet import ObstacleKind
from torque.physics.vehicle import Vehicle

_THUD_MIN_NS = 15.0
"""Impacts below this impulse (N·s) are rolling noise, not worth a sound."""
_THUD_FULL_NS = 90.0
_THUD_GAP_S = 0.09
SLAM_NS = 60.0
"""A landing at least this hard (N·s) also slams: a deep boom under the thud."""
_SLAM_FULL_NS = 110.0
_WIND_QUIET_MS = 3.0
"""Wind (m/s) at the driver below which the wind loop is silent."""
_WIND_SPAN_MS = 9.0
"""The wind loop rises to full over this much more wind."""
_WIND_LOUDEST = 0.55
_ENDINGS = {
    EndReason.CORE_HIT_GROUND: "crash",
    EndReason.CORE_HIT_ROOF: "crash",
    EndReason.CORE_HIT_OBSTACLE: "crash",
    EndReason.FELL_APART: "crash",
    EndReason.OUT_OF_ENERGY: "power_down",
    EndReason.STUCK: "stuck",
    EndReason.DROWNED: "glug",
}


_SPLASH_GAP_S = 0.25
"""Least time between two splash sounds, so a bobbing frame doesn't chatter."""

ENGINE_LEVEL = 0.85
"""Channel volume of the engine; its loudness under load is part of the synthesis."""


def wind_level(vehicle: Vehicle) -> float:
    """Loudness of the wind loop: silent in a light breeze, full in a strong gale."""
    wx, wy = vehicle.air.at(vehicle.core.body.position.y)
    speed = math.hypot(wx, wy)
    return max(0.0, min(_WIND_LOUDEST, (speed - _WIND_QUIET_MS) / _WIND_SPAN_MS * _WIND_LOUDEST))


class RunSounds:
    def __init__(self, audio: Audio, session: RunSession) -> None:
        self.audio = audio
        self.session = session
        self._levels: dict[str, float] = {}
        self._broken_links = 0
        self._detached = 0
        self._popped = 0
        self._splash_wait = 0.0
        self._thud_cooldown = 0.0
        self.last_impact = 0.0
        """Strongest ground impact (N·s) in the last update, for screen shake."""
        self._ended = False
        self._actuators_on = session.vehicle.actuators_on
        self._overheated = False
        self._delayed: list[tuple[float, str, float]] = []
        audio.stop_loops()
        motors = any(w.motor is not None for w in session.vehicle.wheels.values())
        # a motorised vehicle's engine cranks and catches; others just get a cue
        self.engine = EngineVoice(audio.rate) if motors else None
        if self.engine is None:
            audio.play("start", 0.8)

    def update(self, dt: float) -> None:
        session = self.session
        if session.is_over:
            if not self._ended:
                self._end()
            self._run_delayed(dt)
            return
        vehicle = session.vehicle
        self._splash_wait = max(0.0, self._splash_wait - dt)
        self._engine()
        thrusting = any(t.firing for t in vehicle.thrusters.values())
        self._loop("thrust", 0.9 if thrusting else 0.0, dt, rate=14.0)
        self._loop("whir", 0.5 if vehicle.actuators_moving() else 0.0, dt, rate=20.0)
        self._loop("wind", wind_level(vehicle), dt, rate=3.0)
        self._loop("flutter", 0.7 * vehicle.wing_shake, dt, rate=12.0)
        overheated = vehicle.rocket_overheated
        if overheated and not self._overheated:
            self.audio.play("fizzle", 0.8)
        self._overheated = overheated
        if vehicle.actuators_on != self._actuators_on:
            self._actuators_on = vehicle.actuators_on
            if vehicle.has_actuators:
                self.audio.play("clunk", 0.7)
        self._impacts(dt)
        if len(vehicle.popped) > self._popped:
            self._popped = len(vehicle.popped)
            self.audio.play("pop", 0.9)
        if session.take_pecks():
            self.audio.play("caw", 0.7)
        for _ in session.take_refuels():
            self.audio.play("refuel", 0.8)
        self._breaks()
        self._run_delayed(dt)

    def strike(self, strike: Strike) -> None:
        """Thunder for a bolt, louder the closer it hit."""
        distance = abs(strike.hit[0] - self.session.vehicle.position[0])
        self.audio.play("thunder", max(0.35, 1.0 - distance / 40.0))

    def clatter(self, clatter: Clatter) -> None:
        """A crusher slamming down or a bridge plank giving way, quieter further off."""
        distance = abs(clatter.x - self.session.vehicle.position[0])
        level = max(0.0, 1.0 - distance / 30.0)
        if level <= 0.05:
            return
        if clatter.kind is ObstacleKind.CRUSHER:
            self.audio.play("slam", level)
        else:
            self.audio.play("creak", 0.7 * level)

    def splash(self, speed: float, *, mud: bool = False) -> None:
        """Something hit the water (or mud); harder hits are louder."""
        if self._splash_wait > 0.0:
            return
        self._splash_wait = _SPLASH_GAP_S
        self.audio.play("squelch" if mud else "splash", min(1.0, 0.35 + speed / 8.0))

    def zone_entered(self) -> None:
        self.audio.play("chime", 0.6)

    def trick(self, size: int = 1) -> None:
        """A stunt landed; combos sound a touch louder."""
        self.audio.play("trick", min(1.0, 0.6 + 0.15 * size))

    def new_best(self) -> None:
        self._delayed.append((0.5, "fanfare", 0.9))

    def stop(self) -> None:
        self.audio.stop_loops()
        self._delayed.clear()

    # ---- internals -----------------------------------------------------------------------

    def _engine(self) -> None:
        engine = self.engine
        if engine is None:
            return
        vehicle = self.session.vehicle
        driven = [w for w in vehicle.wheels.values() if w.motor is not None]
        spin = sum(
            abs(w.body.angular_velocity - w.motor.a.angular_velocity) / max(w.max_rate, 1e-6)
            for w in driven
            if w.motor is not None
        ) / max(1, len(driven))
        load = abs(vehicle.throttle) if vehicle.has_energy else 0.0
        # revs follow the wheels, but a loaded engine revs up even while the wheels are held
        engine.set(min(1.0, max(spin, 0.35 * load)), load)
        self.audio.stream("engine", engine.render, ENGINE_LEVEL)

    def _loop(self, name: str, target: float, dt: float, *, rate: float = 8.0) -> None:
        current = self._levels.get(name, 0.0)
        current += (target - current) * (1.0 - math.exp(-rate * dt))
        if current < 0.005:
            current = 0.0
        self._levels[name] = current
        self.audio.set_loop(name, current)

    def _impacts(self, dt: float) -> None:
        self._thud_cooldown = max(0.0, self._thud_cooldown - dt)
        impacts = self.session.take_impacts()
        strongest = max(impacts, default=0.0)
        self.last_impact = strongest
        if strongest < _THUD_MIN_NS or self._thud_cooldown > 0.0:
            return
        level = (strongest - _THUD_MIN_NS) / (_THUD_FULL_NS - _THUD_MIN_NS)
        self.audio.play("thud", 0.25 + 0.75 * min(1.0, level))
        if strongest >= SLAM_NS:
            slam = (strongest - SLAM_NS) / (_SLAM_FULL_NS - SLAM_NS)
            self.audio.play("slam", 0.5 + 0.5 * min(1.0, slam))
        self._thud_cooldown = _THUD_GAP_S

    def _breaks(self) -> None:
        vehicle = self.session.vehicle
        links, wheels = len(vehicle.broken_links), len(vehicle.detached_wheels)
        if links > self._broken_links:
            self.audio.play("snap", min(1.0, 0.7 + 0.15 * (links - self._broken_links)))
        if wheels > self._detached:
            self.audio.play("clank", 0.9)
        self._broken_links, self._detached = links, wheels

    def _end(self) -> None:
        self._ended = True
        self.audio.stop_loops()
        self._levels.clear()
        result = self.session.result
        if result is not None and (name := _ENDINGS.get(result.reason)) is not None:
            self.audio.play(name, 0.9)

    def _run_delayed(self, dt: float) -> None:
        pending: list[tuple[float, str, float]] = []
        for delay, name, volume in self._delayed:
            remaining = delay - dt
            if remaining <= 0.0:
                self.audio.play(name, volume)
            else:
                pending.append((remaining, name, volume))
        self._delayed = pending
