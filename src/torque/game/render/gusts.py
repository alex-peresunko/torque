"""Wind made visible: faint streaks that race across the sky with the wind.

Purely visual, with its own random generator. Streaks appear across the view at random
heights, more of them and longer where the wind is stronger (so mostly high up), and are
carried by the wind blowing at their height.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.physics.wind import AirFlow

_MAX_STREAKS = 70
_RATE_PER_MS = 3.0
"""Streaks per second across the view, per m/s of wind at the camera's height."""
_MIN_WIND = 1.5
"""Below this wind (m/s) no streaks are drawn."""
_COLOR = (236, 244, 255)


@dataclass
class _Streak:
    x: float
    y: float
    life: float
    length: float
    """Length as a share of the distance the wind blows in 0.15 s."""
    age: float = 0.0


class Gusts:
    def __init__(self, seed: int = 0) -> None:
        self.streaks: list[_Streak] = []
        self._rng = random.Random(seed ^ 0x6A57)
        self._due = 0.0
        self._air = AirFlow()

    def update(self, dt: float, air: AirFlow, camera: Camera) -> None:
        """Carry the streaks with ``air`` and sprinkle new ones over the view."""
        self._air = air
        for s in self.streaks:
            wx, wy = air.at(s.y)
            s.x += wx * dt
            s.y += wy * dt
            s.age += dt
        self.streaks = [s for s in self.streaks if s.age < s.life]
        if dt <= 0.0:
            return
        left, top, width, height = camera.viewport
        x0, y1 = camera.screen_to_world(left, top)
        x1, y0 = camera.screen_to_world(left + width, top + height)
        rng = self._rng
        wx, wy = air.at(0.5 * (y0 + y1))
        self._due += _RATE_PER_MS * math.hypot(wx, wy) * dt
        while self._due >= 1.0:
            self._due -= 1.0
            if len(self.streaks) >= _MAX_STREAKS:
                continue
            y = rng.uniform(y0, y1)
            if math.hypot(*air.at(y)) < _MIN_WIND:
                continue
            self.streaks.append(
                _Streak(
                    rng.uniform(x0, x1),
                    y,
                    life=rng.uniform(0.5, 1.1),
                    length=rng.uniform(0.6, 1.6),
                )
            )

    def draw(self, canvas: Canvas, camera: Camera) -> None:
        for s in self.streaks:
            wx, wy = self._air.at(s.y)
            speed = math.hypot(wx, wy)
            if speed < _MIN_WIND:
                continue
            t = s.age / s.life
            fade = math.sin(math.pi * t)  # in and out
            alpha = round(min(1.0, speed / 10.0) * 140 * fade / 8) * 8
            if alpha <= 0:
                continue
            k = 0.15 * s.length
            head = camera.world_to_screen(s.x, s.y)
            tail = camera.world_to_screen(s.x - wx * k, s.y - wy * k)
            width = max(1.0, camera.scale(0.022))
            canvas.line(tail, head, width, (*_COLOR, alpha))
