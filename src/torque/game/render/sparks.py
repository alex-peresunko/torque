"""Sparks where metal meets the ground: a tyre bottoming out on its rim, or the frame scraping.

Purely visual, like :mod:`torque.game.render.dust`: its own random generator, so it never
affects the simulation or replays.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pymunk

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.vehicle import Vehicle

_MAX_SPARKS = 220
RIM_FORCE_N = 400.0
"""Rim stop force above which a bottomed-out tyre throws sparks."""
LANDING_NS = 45.0
"""A landing at least this hard (N·s) strikes sparks from the wheels it lands on."""
SCRAPE_SPEED = 2.5
"""Frame parts dragged over the ground faster than this (m/s) throw sparks."""
_GRAVITY = -9.81
_HOT: theme.Color = (255, 214, 110)
_GLOW: theme.Color = (255, 150, 50)


@dataclass
class _Spark:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    age: float = 0.0


class Sparks:
    def __init__(self, seed: int = 0) -> None:
        self.sparks: list[_Spark] = []
        self._rng = random.Random(seed ^ 0x5EED)

    def update(self, dt: float, vehicle: Vehicle, impact: float = 0.0) -> None:
        """Move the sparks and strike new ones where the vehicle grinds on the ground.
        ``impact`` is the hardest ground impact since the last update, in N·s."""
        for s in self.sparks:
            s.age += dt
            s.vy += _GRAVITY * dt
            s.x += s.vx * dt
            s.y += s.vy * dt
        self.sparks = [s for s in self.sparks if s.age < s.life]
        if dt <= 0.0:
            return

        for wheel in vehicle.wheels.values():
            if wheel.detached:
                continue
            force = wheel.axle.impulse / max(1e-6, _step(vehicle))
            if force < RIM_FORCE_N and impact < LANDING_NS:
                continue
            point = _contact(wheel.body)
            if point is not None:
                hard = max(force / RIM_FORCE_N, impact / LANDING_NS)
                count = min(16, int(5 * hard))
                self._burst(point, wheel.body.velocity, count, spread=1.0)

        bodies = [n.body for n in vehicle.nodes.values() if not n.is_core]
        bodies += [lk.body for lk in vehicle.links.values() if lk.body is not None]
        for body in bodies:
            speed = body.velocity.length
            if speed < SCRAPE_SPEED:
                continue
            point = _contact(body)
            if point is not None:
                count = 1 + int(self._rng.random() * min(4.0, speed / 3.0))
                self._burst(point, body.velocity, count, spread=0.6)

    def _burst(
        self, point: tuple[float, float], velocity: pymunk.Vec2d, count: int, *, spread: float
    ) -> None:
        rng = self._rng
        vx, vy = velocity
        for _ in range(count):
            if len(self.sparks) >= _MAX_SPARKS:
                return
            # skimming low along the ground, thrown back from a moving part, both ways from
            # a part that lands nearly straight down
            angle = math.radians(rng.uniform(6.0, 38.0))
            speed = rng.uniform(2.5, 6.5) * spread + abs(vx) * 0.35
            ahead = 1.0 if vx < 0.0 else -1.0
            back = rng.choice((-1.0, 1.0)) if abs(vx) < 1.0 else ahead
            self.sparks.append(
                _Spark(
                    x=point[0],
                    y=point[1] + 0.02,
                    vx=back * math.cos(angle) * speed + vx * 0.3,
                    vy=math.sin(angle) * speed + max(0.0, vy) * 0.2,
                    life=rng.uniform(0.18, 0.45),
                )
            )

    def draw(self, canvas: Canvas, camera: Camera) -> None:
        with canvas.unlit():
            self._draw(canvas, camera)

    def _draw(self, canvas: Canvas, camera: Camera) -> None:
        for s in self.sparks:
            t = s.age / s.life
            head = camera.world_to_screen(s.x, s.y)
            # a short streak along the motion: brighter and longer while fresh
            trail = 0.035 * (1.0 - 0.5 * t)
            tail = camera.world_to_screen(s.x - s.vx * trail, s.y - s.vy * trail)
            width = max(1.0, camera.scale(0.025) * (1.0 - 0.6 * t))
            alpha = round(230 * (1.0 - t) ** 1.2 / 8) * 8
            if alpha <= 0:
                continue
            canvas.glow(head, max(4, round(camera.scale(0.09) / 4) * 4), _GLOW, alpha // 3)
            canvas.line(tail, head, width, (*_HOT, alpha))


def _step(vehicle: Vehicle) -> float:
    space = vehicle.core.body.space
    return space.current_time_step if space is not None and space.current_time_step else 1 / 120


def _contact(body: pymunk.Body) -> tuple[float, float] | None:
    """Where ``body`` touches the ground right now, if it does."""
    found: list[tuple[float, float]] = []

    def take(arbiter: pymunk.Arbiter) -> None:
        points = arbiter.contact_point_set.points
        if points and not found:
            p = points[0].point_a
            found.append((p.x, p.y))

    body.each_arbiter(take)
    return found[0] if found else None
