"""Birds on screen: small dark gull silhouettes flapping along with their flock."""

from __future__ import annotations

import math

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.physics.birds import Birds

_INK = (40, 44, 58)
_SPAN_M = 0.36
"""Length of one wing, shoulder to tip."""
_FLAP_HZ = 2.6
_BODY = ((0.2, 0.02), (0.12, 0.05), (-0.06, 0.04), (-0.2, 0.02), (-0.25, -0.03), (-0.06, -0.04))
"""Body and tail, facing right (metres from the bird's centre)."""


def _wing(x: float, y: float, side: float, lift: float) -> list[tuple[float, float]]:
    """One tapered wing as a closed outline: thick at the shoulder, pointed at the tip."""
    shoulder = (x, y + 0.01)
    elbow = (x + side * _SPAN_M * 0.45, y + 0.05 + lift * _SPAN_M * 0.35)
    tip = (x + side * _SPAN_M, y + lift * _SPAN_M * 0.85 - 0.02)
    top = [(shoulder[0], shoulder[1] + 0.035), (elbow[0], elbow[1] + 0.025), tip]
    bottom = [(elbow[0], elbow[1] - 0.02), (shoulder[0], shoulder[1] - 0.03)]
    return top + bottom


def draw_birds(canvas: Canvas, camera: Camera, birds: Birds, t: float) -> None:
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    for flock in birds.flocks_between(x0, x1):
        heading = flock.heading(t)
        for i, (x, y) in enumerate(birds.positions(flock, t)):
            if not x0 <= x <= x1:
                continue
            # wings beat down fast and lift slowly; birds take turns, so the flock ripples
            beat = math.sin(math.tau * _FLAP_HZ * t + i * 1.3)
            lift = 0.7 * beat if beat > 0.0 else 0.45 * beat
            body = [camera.world_to_screen(x + heading * bx, y + by) for bx, by in _BODY]
            canvas.polygon(body, _INK)
            for side in (-1.0, 1.0):
                wing = _wing(x, y, side, lift + 0.15)
                canvas.polygon([camera.world_to_screen(wx, wy) for wx, wy in wing], _INK)
