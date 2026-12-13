"""Turns what happens in a run into sound: engine, thrusters, actuators, impacts, breaks, endings.

Call :meth:`RunSounds.update` once per frame. It only reads the session's state, apart from
draining the impacts the session queues up for it.
"""

from __future__ import annotations

import math

from torque.game.audio.mixer import Audio
from torque.physics.session import EndReason, RunSession

_THUD_MIN_NS = 15.0
"""Impacts below this impulse (N·s) are rolling noise, not worth a sound."""
_THUD_FULL_NS = 90.0
_THUD_GAP_S = 0.09
_ENDINGS = {
    EndReason.CORE_HIT_GROUND: "crash",
    EndReason.FELL_APART: "crash",
    EndReason.OUT_OF_ENERGY: "power_down",
    EndReason.STUCK: "stuck",
}


_ENGINE_LAYERS = ("engine_idle", "engine_low", "engine_mid", "engine_high")
"""Engine loops from idle to full revs; pygame can't pitch-shift, so revs cross-fade them."""


def _crossfade(position: float, count: int) -> list[float]:
    """Equal-power gains for ``count`` layers at ``position`` in [0, 1] (0 = first layer)."""
    x = max(0.0, min(1.0, position)) * (count - 1)
    lower = min(int(x), count - 2)
    t = x - lower
    gains = [0.0] * count
    gains[lower] = math.cos(t * math.pi / 2)
    gains[lower + 1] = math.sin(t * math.pi / 2)
    return gains


class RunSounds:
    def __init__(self, audio: Audio, session: RunSession) -> None:
        self.audio = audio
        self.session = session
        self._levels: dict[str, float] = {}
        self._broken_links = 0
        self._detached = 0
        self._thud_cooldown = 0.0
        self._ended = False
        self._actuators_on = session.vehicle.actuators_on
        self._delayed: list[tuple[float, str, float]] = []
        audio.stop_loops()
        audio.play("start", 0.8)

    def update(self, dt: float) -> None:
        session = self.session
        if session.is_over:
            if not self._ended:
                self._end()
            self._run_delayed(dt)
            return
        vehicle = session.vehicle
        self._engine(dt)
        thrusting = any(t.firing for t in vehicle.thrusters.values())
        self._loop("thrust", 0.9 if thrusting else 0.0, dt, rate=14.0)
        self._loop("whir", 0.5 if vehicle.actuators_moving() else 0.0, dt, rate=20.0)
        if vehicle.actuators_on != self._actuators_on:
            self._actuators_on = vehicle.actuators_on
            if vehicle.has_actuators:
                self.audio.play("clunk", 0.7)
        self._impacts(dt)
        for _ in session.take_refuels():
            self.audio.play("refuel", 0.8)
        self._breaks()
        self._run_delayed(dt)

    def zone_entered(self) -> None:
        self.audio.play("chime", 0.6)

    def new_best(self) -> None:
        self._delayed.append((0.5, "fanfare", 0.9))

    def stop(self) -> None:
        self.audio.stop_loops()
        self._delayed.clear()

    # ---- internals -----------------------------------------------------------------------

    def _engine(self, dt: float) -> None:
        vehicle = self.session.vehicle
        driven = [w for w in vehicle.wheels.values() if w.motor is not None]
        if driven:
            spin = sum(
                abs(w.body.angular_velocity - w.motor.a.angular_velocity) / max(w.max_rate, 1e-6)
                for w in driven
                if w.motor is not None
            ) / len(driven)
            load = abs(vehicle.throttle) if vehicle.has_energy else 0.0
            # revs follow the wheels, but a loaded engine revs up even while stalled
            rpm = min(1.0, max(spin, 0.35 * load))
            level = 0.35 + 0.45 * load + 0.2 * rpm
        else:
            rpm, level = 0.0, 0.0
        for name, gain in zip(_ENGINE_LAYERS, _crossfade(rpm, len(_ENGINE_LAYERS)), strict=True):
            self._loop(name, level * gain, dt, rate=10.0)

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
        if strongest < _THUD_MIN_NS or self._thud_cooldown > 0.0:
            return
        level = (strongest - _THUD_MIN_NS) / (_THUD_FULL_NS - _THUD_MIN_NS)
        self.audio.play("thud", 0.25 + 0.75 * min(1.0, level))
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
