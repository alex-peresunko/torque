"""The window and taskbar/Dock icon: the game's amber gear on a dark tile, drawn in code."""

from __future__ import annotations

import math

import pygame

from torque.game.render.canvas import Canvas, SurfaceCanvas
from torque.game.ui import theme

ICON_SIZE = 256
_SUPERSAMPLE = 4


def gear_points(
    center: tuple[float, float], outer: float, root: float, teeth: int
) -> list[tuple[float, float]]:
    """A gear outline with flat-topped, slightly tapered teeth."""
    cx, cy = center
    step = 2 * math.pi / teeth
    points: list[tuple[float, float]] = []
    for k in range(teeth):
        a = k * step - math.pi / 2
        for offset, r in ((-0.30, root), (-0.17, outer), (0.17, outer), (0.30, root)):
            angle = a + offset * step
            points.append((cx + math.cos(angle) * r, cy + math.sin(angle) * r))
    return points


def draw_window_icon(canvas: Canvas) -> None:
    """Paint the icon to fill ``canvas`` (square)."""
    size = canvas.get_width()
    s = size / 64  # designed on a 64-unit grid
    tile = pygame.Rect(round(2 * s), round(2 * s), round(60 * s), round(60 * s))
    canvas.rounded_rect(tile, (*theme.BUILD_BG, 255), round(13 * s))
    canvas.rounded_rect(
        tile.inflate(-round(2 * s), -round(2 * s)),
        (*theme.BUILD_BG_TOP, 255),
        round(12 * s),
    )
    center = (size / 2, size / 2)
    canvas.polygon(gear_points(center, 25 * s, 19.5 * s, 10), theme.ACCENT)
    canvas.circle(center, 11 * s, theme.PANEL)
    canvas.circle(center, 4.5 * s, theme.ACCENT)


def make_window_icon(size: int = ICON_SIZE) -> pygame.Surface:
    """The icon as a surface, drawn large and scaled down for smooth edges."""
    big = pygame.Surface((size * _SUPERSAMPLE, size * _SUPERSAMPLE), pygame.SRCALPHA)
    draw_window_icon(SurfaceCanvas(big))
    return pygame.transform.smoothscale(big, (size, size))
