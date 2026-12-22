"""Dust kicked up where the wheels meet the ground.

Purely visual: puffs are spawned from the vehicle's wheel bodies each frame, drift, grow and
fade. They have their own random generator, so they never affect the simulation or replays.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.vehicle import Vehicle

HeightFn = Callable[[float], float]
ColorFn = Callable[[float], theme.Color]

_MAX_PUFFS = 220
_SMOKE: theme.Color = (226, 222, 224)
_CONTACT_M = 0.16
"""How close a wheel's bottom must be to the ground line to raise dust (the ground
collides as segments ~0.1 m thick)."""
_RATE = 55.0
"""Puffs per second from a wheel at full intensity."""


@dataclass
class _Puff:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    life: float
    color: theme.Color
    age: float = 0.0


class Dust:
    def __init__(self, seed: int = 0) -> None:
        self.puffs: list[_Puff] = []
        self._rng = random.Random(seed)
        self._due: dict[int, float] = {}
        self._smoke_due = 0.0

    def update(self, dt: float, vehicle: Vehicle, height: HeightFn, color_at: ColorFn) -> None:
        """Age the puffs and raise new ones under wheels that roll or spin on the ground."""
        for p in self.puffs:
            p.age += dt
            drag = math.exp(-2.2 * dt)
            p.vx *= drag
            p.vy = p.vy * drag + 0.35 * dt  # warm dust drifts up a little
            p.x += p.vx * dt
            p.y += p.vy * dt
        self.puffs = [p for p in self.puffs if p.age < p.life]

        for wheel_id, wheel in vehicle.wheels.items():
            x, y = wheel.body.position
            r = wheel.shape.radius
            ground = height(x)
            if y - r - ground > _CONTACT_M:
                self._due[wheel_id] = 0.0
                continue
            vx, vy = wheel.body.velocity
            speed = math.hypot(vx, vy)
            slip = abs(abs(wheel.body.angular_velocity) * r - speed)
            intensity = min(1.0, speed * 0.09 + slip * 0.3)
            if intensity < 0.08:
                continue
            due = self._due.get(wheel_id, 0.0) + _RATE * intensity * dt
            while due >= 1.0 and len(self.puffs) < _MAX_PUFFS:
                due -= 1.0
                self._emit(x, ground, vx, r, intensity=intensity, color=color_at(x))
            self._due[wheel_id] = min(due, 1.0)

        self._smoke(dt, vehicle)

    def _smoke(self, dt: float, vehicle: Vehicle) -> None:
        """Pale smoke rolling out behind every burning rocket."""
        rng = self._rng
        for t in vehicle.thrusters.values():
            link = vehicle.links[t.link_id]
            if not t.firing or link.body is None or link.shape is None:
                continue
            a = link.body.local_to_world(link.shape.a)
            b = link.body.local_to_world(link.shape.b)
            push = (b - a).normalized() * (1.0 if t.direction > 0 else -1.0)
            nozzle = (a + b) / 2 - push * 0.6
            self._smoke_due += 45.0 * dt
            while self._smoke_due >= 1.0:
                self._smoke_due -= 1.0
                if len(self.puffs) >= _MAX_PUFFS:
                    continue
                drift = link.body.velocity * 0.3 - push * rng.uniform(2.0, 5.0)
                self.puffs.append(
                    _Puff(
                        x=nozzle.x,
                        y=nozzle.y,
                        vx=drift.x + rng.uniform(-0.5, 0.5),
                        vy=drift.y + rng.uniform(-0.3, 0.7),
                        size=rng.uniform(0.16, 0.3),
                        life=rng.uniform(0.9, 1.9),
                        color=_SMOKE,
                    )
                )

    def _emit(
        self, x: float, ground: float, vx: float, r: float, *, intensity: float, color: theme.Color
    ) -> None:
        rng = self._rng
        back = -1.0 if vx >= 0 else 1.0  # thrown out behind the wheel
        self.puffs.append(
            _Puff(
                x=x + back * r * rng.uniform(0.1, 0.6),
                y=ground + rng.uniform(0.0, 0.12),
                vx=back * rng.uniform(0.4, 2.2) * intensity + vx * 0.15,
                vy=rng.uniform(0.3, 1.4) * intensity,
                size=r * rng.uniform(0.5, 0.9),
                life=rng.uniform(0.6, 1.3),
                color=color,
            )
        )

    def draw(self, canvas: Canvas, camera: Camera) -> None:
        for p in self.puffs:
            t = p.age / p.life
            radius = camera.scale(p.size * (1.0 + 1.8 * t))
            # rounded to steps so the software canvas can reuse its glow images
            radius_px = max(4, round(radius / 4) * 4)
            alpha = round(190 * (1.0 - t) ** 1.6 * min(1.0, p.age * 12) / 8) * 8
            if alpha <= 0:
                continue
            canvas.glow(camera.world_to_screen(p.x, p.y), radius_px, p.color, alpha)
