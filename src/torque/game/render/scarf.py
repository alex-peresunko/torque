"""The driver's scarf: a short cloth ribbon that streams behind the helmet.

A chain of points moved by verlet steps in the wind. Cosmetic: it reads the vehicle and never
touches the simulation.
"""

from __future__ import annotations

import math

import numpy as np

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.vehicle import Vehicle

_LINKS = 9
_LINK_M = 0.105
_STEP = 1 / 120
_MAX_STEPS = 12
_CLOTH: theme.Color = (232, 48, 62)
_FOLD: theme.Color = (160, 22, 48)
_STRIPE: theme.Color = (255, 236, 214)


class Scarf:
    def __init__(self, vehicle: Vehicle) -> None:
        x, y = self._knot(vehicle)
        self.points = np.array([(x - k * _LINK_M, y) for k in range(_LINKS + 1)])
        self._last = self.points.copy()
        self._due = 0.0
        self._t = 0.0

    @staticmethod
    def _knot(vehicle: Vehicle) -> tuple[float, float]:
        """Tied at the back of the neck, turning with the helmet."""
        body, r = vehicle.core.body, vehicle.core.shape.radius
        knot = body.local_to_world((-r * 0.62, -r * 0.62))
        return knot.x, knot.y

    def update(self, dt: float, vehicle: Vehicle) -> None:
        knot = self._knot(vehicle)
        if math.dist(knot, self.points[0]) > 3.0:  # moved away at once: start over
            self.__init__(vehicle)  # type: ignore[misc]
            return
        self._due += dt
        steps = min(_MAX_STEPS, int(self._due / _STEP))
        self._due = min(self._due - steps * _STEP, _STEP)
        if steps == 0:
            return
        start = self.points[0].copy()
        wind = np.array(vehicle.air.at(knot[1]))
        for k in range(1, steps + 1):
            self._step(start + (np.array(knot) - start) * (k / steps), wind)

    def _step(self, knot: np.ndarray, wind: np.ndarray) -> None:
        self._t += _STEP
        p, last = self.points, self._last
        velocity = (p - last) / _STEP
        air = wind - velocity
        # the cloth flutters across the flow, more toward its free end
        flow = math.hypot(air[-1, 0], air[-1, 1])
        ripple = np.sin(self._t * (9.0 + 1.1 * flow) - np.arange(len(p)) * 1.1)
        push = air * 5.0
        push[:, 1] += ripple * (1.5 + flow * 2.2) * np.linspace(0.2, 1.0, len(p))
        push[:, 1] -= 6.0
        moved = p + (p - last) * 0.985 + push * _STEP * _STEP
        self._last = p
        moved[0] = knot
        for _ in range(4):
            for i in range(_LINKS):
                gap = moved[i + 1] - moved[i]
                d = math.hypot(gap[0], gap[1]) or 1e-9
                fix = gap * (1.0 - _LINK_M / d)
                if i == 0:
                    moved[1] -= fix
                else:
                    moved[i] += fix * 0.5
                    moved[i + 1] -= fix * 0.5
        self.points = moved

    def draw(self, canvas: Canvas, camera: Camera, knot: tuple[float, float]) -> None:
        """Drawn from ``knot``: where the helmet appears this frame."""
        shift = np.array(knot) - self.points[0]
        chain = self.points + shift
        along = np.gradient(chain, axis=0)
        along /= np.maximum(np.hypot(along[:, 0], along[:, 1]), 1e-9)[:, None]
        normal = np.stack((-along[:, 1], along[:, 0]), axis=1)
        width = np.linspace(0.045, 0.085, len(chain))[:, None]
        upper = [camera.world_to_screen(*p) for p in (chain + normal * width).tolist()]
        lower = [camera.world_to_screen(*p) for p in (chain - normal * width).tolist()]
        canvas.polygon([*upper, *reversed(lower)], _CLOTH)
        canvas.gradient_strip(upper, lower, (*theme.shade(_CLOTH, 1.25), 150), (*_FOLD, 220))
        for i in (len(chain) - 3, len(chain) - 2):
            canvas.line(upper[i], lower[i], max(1.5, camera.scale(0.03)), _STRIPE, round_caps=False)

    def knot_at(self, vehicle: Vehicle) -> tuple[float, float]:
        return self._knot(vehicle)
