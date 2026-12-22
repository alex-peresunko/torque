"""What drifts in the air of each zone: petals, fireflies, snow, embers.

Every particle is a function of time and the camera, wrapping around the view at its own
depth, so there is no state to update and nothing can touch the simulation.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.moods import Drift, Mood
from torque.game.ui import theme

_COUNT = {
    Drift.PETALS: 34,
    Drift.LEAVES: 22,
    Drift.MOTES: 34,
    Drift.FIREFLIES: 38,
    Drift.SAND: 46,
    Drift.SNOW: 120,
    Drift.SPORES: 46,
    Drift.EMBERS: 52,
}
_FLOW = {
    Drift.PETALS: (-46.0, 20.0),
    Drift.LEAVES: (-58.0, 30.0),
    Drift.MOTES: (-9.0, -4.0),
    Drift.FIREFLIES: (-4.0, 0.0),
    Drift.SAND: (-330.0, 12.0),
    Drift.SNOW: (-62.0, 62.0),
    Drift.SPORES: (5.0, -9.0),
    Drift.EMBERS: (-34.0, -44.0),
}
"""How each kind moves, px/s (x right, y down)."""
_PETALS: tuple[theme.Color, ...] = ((255, 244, 246), (255, 196, 214), (255, 222, 150))
_LEAVES: tuple[theme.Color, ...] = ((238, 190, 74), (220, 128, 58), (150, 184, 74))
_FIREFLY: theme.Color = (226, 255, 120)
_SPORE: theme.Color = (120, 236, 255)
_EMBER: theme.Color = (255, 142, 56)
_MARGIN = 40.0


def draw_drift(
    canvas: Canvas, camera: Camera, mood: Mood, time: float, height: Callable[[float], float]
) -> None:
    """The zone's floating things, over the world but not under its ``height``."""
    w, h = canvas.get_size()
    kind = mood.drift
    vx, vy = _FLOW[kind]
    cam_x, cam_y = camera.cx * camera.ppm, camera.cy * camera.ppm
    span_x, span_y = w + 2 * _MARGIN, h + 2 * _MARGIN
    for i in range(_COUNT[kind]):
        near = 0.35 + 1.05 * hash01(i, 501)
        speed = 0.6 + 0.8 * hash01(i, 502)
        phase = hash01(i, 503) * math.tau
        sway = math.sin(time * (0.7 + speed) + phase)
        x = hash01(i, 504) * span_x + vx * speed * near * time - cam_x * near * 0.8
        y = hash01(i, 505) * span_y + vy * speed * near * time + cam_y * near * 0.8
        x = (x + sway * 16 * near) % span_x - _MARGIN
        y = (y + math.cos(time * 0.9 * speed + phase) * 10 * near) % span_y - _MARGIN
        wx, wy = camera.screen_to_world(x, y)
        if wy < height(wx):
            continue
        _paint(canvas, kind, i, (x, y), near=near, t=time * speed + phase, mood=mood)


def _paint(
    canvas: Canvas,
    kind: Drift,
    i: int,
    at: tuple[float, float],
    *,
    near: float,
    t: float,
    mood: Mood,
) -> None:
    x, y = at
    match kind:
        case Drift.PETALS | Drift.LEAVES:
            tones = _PETALS if kind is Drift.PETALS else _LEAVES
            long = (3.4 if kind is Drift.PETALS else 5.4) * near
            a, flip = t * 1.1, math.cos(t * 2.3)
            ux, uy = math.cos(a) * long, math.sin(a) * long
            nx, ny = -uy * 0.5 * flip, ux * 0.5 * flip
            tone = theme.shade(tones[i % len(tones)], 0.86 + 0.14 * abs(flip))
            canvas.polygon(
                [(x - ux, y - uy), (x + nx, y + ny), (x + ux, y + uy), (x - nx, y - ny)],
                (*tone, 225),
            )
        case Drift.MOTES:
            alpha = round(70 * (0.6 + 0.4 * math.sin(t * 1.3)) / 8) * 8
            canvas.glow(at, max(2, round(4.5 * near)), theme.shade(mood.sun, 1.1), alpha * 2)
        case Drift.FIREFLIES | Drift.SPORES:
            tone = _FIREFLY if kind is Drift.FIREFLIES else _SPORE
            pulse = max(0.0, math.sin(t * 1.7)) ** 2 if kind is Drift.FIREFLIES else 0.55
            alpha = round(230 * (0.12 + 0.88 * pulse) / 16) * 16
            canvas.glow(at, round(4 + 11 * near), tone, round(alpha * 0.45))
            canvas.circle(at, max(1.0, 1.5 * near), (*theme.shade(tone, 1.5), min(255, alpha)))
        case Drift.EMBERS:
            alpha = round(230 * (0.35 + 0.65 * abs(math.sin(t * 2.9))) / 16) * 16
            canvas.glow(at, round(3 + 7 * near), _EMBER, round(alpha * 0.4))
            canvas.circle(at, max(1.0, 1.35 * near), (255, 208, 130, min(255, alpha)))
        case Drift.SAND:
            tail = (x + 26 * near, y - 1.5 * near)
            canvas.line(at, tail, max(1.0, 1.2 * near), (*theme.shade(mood.fog, 1.35), 70))
        case Drift.SNOW:
            canvas.circle(at, max(1.0, 2.1 * near), (240, 248, 255, round(110 + 90 * near)))
