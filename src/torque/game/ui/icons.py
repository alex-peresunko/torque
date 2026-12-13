"""Small procedural toolbar icons, drawn with the same painters as the parts themselves."""

from __future__ import annotations

import math

import pygame

from torque.game.editor import Tool
from torque.game.render import draw, prims
from torque.game.ui import theme


def draw_tool_icon(surface: pygame.Surface, tool: Tool, rect: pygame.Rect, active: bool) -> None:
    cx, cy = rect.center
    half = rect.width / 2
    a = (rect.x + 3, rect.bottom - 4)
    b = (rect.right - 3, rect.y + 4)
    match tool:
        case Tool.BEAM:
            draw.paint_beam(surface, a, b, 6)
        case Tool.SPRING:
            draw.paint_spring(surface, a, b, 0.55)
        case Tool.NODE:
            draw.paint_node(surface, (cx, cy), 6)
        case Tool.WHEEL:
            draw.paint_wheel(surface, (cx, cy), half - 1, math.pi / 2, driven=False)
        case Tool.MOTOR:
            draw.paint_wheel(surface, (cx, cy), half - 1, math.pi / 2, driven=True)
        case Tool.BALLAST:
            draw.paint_ballast(surface, (cx, cy), half - 3, 2)
        case Tool.CORE:
            draw.paint_core(surface, (cx, cy), half - 2, 0.0)
        case Tool.MOVE:
            _move_icon(surface, (cx, cy), half - 2, theme.ACCENT if active else theme.TEXT)
        case Tool.DELETE:
            r = half - 5
            prims.line(surface, (cx - r, cy - r), (cx + r, cy + r), 4, theme.ERROR)
            prims.line(surface, (cx - r, cy + r), (cx + r, cy - r), 4, theme.ERROR)


def _move_icon(
    surface: pygame.Surface, c: tuple[float, float], r: float, color: theme.Color
) -> None:
    x, y = c
    prims.line(surface, (x - r + 2, y), (x + r - 2, y), 2.5, color)
    prims.line(surface, (x, y - r + 2), (x, y + r - 2), 2.5, color)
    head = 5.0
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        tip = (x + dx * r, y + dy * r)
        left = (tip[0] - dx * head - dy * head, tip[1] - dy * head - dx * head)
        right = (tip[0] - dx * head + dy * head, tip[1] - dy * head + dx * head)
        prims.polygon(surface, [tip, left, right], color)
