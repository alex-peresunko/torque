"""Small procedural toolbar icons, drawn with the same painters as the parts themselves."""

from __future__ import annotations

import math

import pygame

from torque.game.editor import Tool
from torque.game.render import parts
from torque.game.render.canvas import Canvas
from torque.game.ui import theme


def draw_tool_icon(canvas: Canvas, tool: Tool, rect: pygame.Rect, active: bool) -> None:
    cx, cy = rect.center
    half = rect.width / 2
    a = (rect.x + 3, rect.bottom - 4)
    b = (rect.right - 3, rect.y + 4)
    match tool:
        case Tool.BEAM:
            parts.paint_beam(canvas, a, b, 6)
        case Tool.SPRING:
            parts.paint_spring(canvas, a, b, 0.55)
        case Tool.ROPE:
            left, right = (rect.x + 3, rect.y + 7), (rect.right - 3, rect.y + 7)
            parts.paint_rope(canvas, left, right, rect.width * 1.25, 0.6)
        case Tool.BUNGEE:
            parts.paint_bungee(canvas, a, b, rect.width * 0.9, 0.6)
        case Tool.BALLOON:
            parts.paint_balloon(
                canvas, (cx + 2, rect.bottom - 1), (cx, cy - 4), half * 0.55, theme.BALLOONS[0]
            )
        case Tool.GYRO:
            parts.paint_gyro(canvas, (cx, cy), half - 3, 0.6, 0.6 if active else 0.0)
        case Tool.PISTON:
            parts.paint_piston(canvas, a, b, rect.width * 0.55, 0.6)
        case Tool.WING:
            parts.paint_wing(canvas, (rect.x + 2, cy + 2), (rect.right - 2, cy + 6), 6)
        case Tool.SKID:
            parts.paint_skid(canvas, (rect.x + 3, cy + 3), (rect.right - 3, cy + 3), 9)
        case Tool.THRUSTER:
            parts.paint_thruster(
                canvas,
                (rect.x + 12, cy),
                (rect.right + 4, cy),
                half - 7,
                toward_b=True,
                firing=True,
                flicker=0.0,
            )
        case Tool.HINGE:
            parts.paint_hinge(canvas, (cx, cy), half - 3, clockwise=False, on=active)
        case Tool.NODE:
            parts.paint_node(canvas, (cx, cy), 6)
        case Tool.WHEEL:
            parts.paint_wheel(canvas, (cx, cy), half - 1, math.pi / 2, driven=False)
        case Tool.MOTOR:
            parts.paint_wheel(canvas, (cx, cy), half - 1, math.pi / 2, driven=True)
        case Tool.BALLAST:
            parts.paint_ballast(canvas, (cx, cy), half - 3, 2)
        case Tool.BATTERY:
            parts.paint_battery_pack(canvas, (cx, cy + 1), half - 4, 2)
        case Tool.CORE:
            parts.paint_core(canvas, (cx, cy), half - 2, 0.0)
        case Tool.MOVE:
            _move_icon(canvas, (cx, cy), half - 2, theme.ACCENT if active else theme.TEXT)
        case Tool.DELETE:
            r = half - 5
            canvas.line((cx - r, cy - r), (cx + r, cy + r), 4, theme.ERROR)
            canvas.line((cx - r, cy + r), (cx + r, cy - r), 4, theme.ERROR)


def _move_icon(canvas: Canvas, c: tuple[float, float], r: float, color: theme.Color) -> None:
    x, y = c
    canvas.line((x - r + 2, y), (x + r - 2, y), 2.5, color)
    canvas.line((x, y - r + 2), (x, y + r - 2), 2.5, color)
    head = 5.0
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        tip = (x + dx * r, y + dy * r)
        left = (tip[0] - dx * head - dy * head, tip[1] - dy * head - dx * head)
        right = (tip[0] - dx * head + dy * head, tip[1] - dy * head + dx * head)
        canvas.polygon([tip, left, right], color)
