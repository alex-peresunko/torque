"""What stands along the track: distance markers, zone signs and fuel boxes."""

from __future__ import annotations

import math

import pygame

from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.ground import ground_palette
from torque.game.ui import theme
from torque.game.ui.widgets import draw_pill, draw_text
from torque.physics.pickups import FuelBoxes
from torque.physics.terrain import TerrainStream

Point = tuple[float, float]


def draw_distance_markers(
    canvas: Canvas,
    camera: Camera,
    terrain: TerrainStream,
    fonts: theme.Fonts,
    start_x: float,
    *,
    best_m: float | None = None,
) -> None:
    x0, x1 = camera.visible_x_range()
    step = 10
    first = math.ceil((x0 - start_x) / step) * step
    for d in range(max(0, first), int(x1 - start_x) + 1, step):
        x = start_x + d
        ground = terrain.generator.height(x)
        if d % 50:
            a = camera.world_to_screen(x, ground - 0.05)
            b = camera.world_to_screen(x, ground + 0.35)
            canvas.line(a, b, max(2.0, camera.scale(0.05)), theme.shade(theme.MARKER, 1.4))
            continue
        top = _flag_post(canvas, camera, x, ground, theme.FLAG if d else theme.TEXT)
        label = "START" if d == 0 else f"{d} m"
        with canvas.unlit():
            draw_pill(canvas, fonts.label, label, (top[0], top[1] - 18), theme.PANEL, alpha=200)

    if best_m is not None and best_m > 1.0:
        x = start_x + best_m
        if x0 <= x <= x1:
            top = _flag_post(canvas, camera, x, terrain.generator.height(x), theme.ACCENT)
            draw_pill(
                canvas,
                fonts.label,
                f"BEST {best_m:.0f} m",
                (top[0], top[1] - 18),
                theme.ACCENT,
                text_color=theme.PANEL,
            )


def draw_zone_signs(
    canvas: Canvas, camera: Camera, terrain: TerrainStream, fonts: theme.Fonts
) -> None:
    """A sign post at the entrance of every zone in view, lit so it reads at night."""
    with canvas.unlit():
        _draw_zone_signs(canvas, camera, terrain, fonts)


def _draw_zone_signs(
    canvas: Canvas, camera: Camera, terrain: TerrainStream, fonts: theme.Fonts
) -> None:
    x0, x1 = camera.visible_x_range(margin_m=4.0)
    gen = terrain.generator
    for zone in gen.plan.zones_between(max(x0, gen.config.start_pad_m), x1):
        if zone.index == 0 or not x0 <= zone.start <= x1:
            continue
        x = zone.start
        ground = gen.height(x)
        base = camera.world_to_screen(x, ground - 0.05)
        top = camera.world_to_screen(x, ground + 2.3)
        post_w = max(2.0, camera.scale(0.08))
        canvas.line(base, top, post_w, theme.MARKER)
        title = zone.display_name.upper()
        level = "REST" if zone.level == 0 else f"LV {zone.level}"
        title_w, title_h = fonts.label.size(title)
        level_w, _ = fonts.label.size(level)
        board = pygame.FRect(0, 0, title_w + level_w + 38, title_h + 14)
        board.midbottom = (top[0], top[1] + 4)
        palette = ground_palette(zone.kind)
        canvas.drop_shadow(board, 6, blur=6, offset=(0, 3), alpha=80)
        canvas.rounded_rect(
            board, (*theme.PANEL, 235), 6, border=(*palette.cap, 255), border_width=2
        )
        draw_text(
            canvas, fonts.label, title, (board.x + 12, board.centery), theme.TEXT, anchor="midleft"
        )
        draw_text(
            canvas,
            fonts.label,
            level,
            (board.right - 10, board.centery),
            palette.cap_light,
            anchor="midright",
        )


_BOX_W_M = 0.8
_BOX_H_M = 0.6
_BOLT = ((0.1, -0.42), (-0.16, 0.04), (0.0, 0.04), (-0.08, 0.42), (0.18, -0.06), (0.02, -0.06))
"""Lightning bolt on a fuel box, in box half-sizes (x right, y down)."""


def draw_fuel_boxes(canvas: Canvas, camera: Camera, fuel: FuelBoxes) -> None:
    """Fuel boxes in view: a glowing battery crate, or a faint outline once taken."""
    with canvas.unlit():
        _draw_fuel_boxes(canvas, camera, fuel)


def _draw_fuel_boxes(canvas: Canvas, camera: Camera, fuel: FuelBoxes) -> None:
    x0, x1 = camera.visible_x_range(margin_m=1.0)
    for box in fuel.between(x0, x1):
        cx, base_y = camera.world_to_screen(box.x, box.y)
        w, h = camera.scale(_BOX_W_M), camera.scale(_BOX_H_M)
        body = pygame.FRect(0, 0, max(6.0, w), max(5.0, h))
        body.midbottom = (cx, base_y + 1)
        if box.collected:
            corners = [body.topleft, body.topright, body.bottomright, body.bottomleft]
            canvas.polygon(corners, (*theme.TEXT, 40))
            continue
        canvas.glow(body.center, round(w * 1.1), theme.OK, 70)
        cap = pygame.FRect(0, 0, max(3.0, w * 0.3), max(2.0, h * 0.14))
        cap.midbottom = (body.centerx, body.top + 1)
        radius = max(2, round(h * 0.16))
        canvas.rounded_rect(cap, (*theme.MARKER, 255), max(1, radius // 2))
        canvas.rounded_rect(
            body, (*theme.OK, 255), radius, border=(*theme.MARKER, 255), border_width=2
        )
        half_w, half_h = body.width / 2, body.height / 2
        bolt = [(body.centerx + bx * half_w, body.centery + by * half_h) for bx, by in _BOLT]
        canvas.polygon(bolt, theme.PANEL)


def _flag_post(
    canvas: Canvas, camera: Camera, x: float, ground: float, color: theme.Color
) -> Point:
    base = camera.world_to_screen(x, ground - 0.05)
    top = camera.world_to_screen(x, ground + 1.7)
    canvas.line(base, top, max(2.0, camera.scale(0.06)), theme.MARKER)
    flag_w, flag_h = camera.scale(0.7), camera.scale(0.42)
    t = pygame.time.get_ticks() / 1000 * 5 + x
    steps = 8
    upper, lower = [], []
    for i in range(steps + 1):
        f = i / steps
        wave = math.sin(t - f * 4) * flag_h * 0.12 * f
        upper.append((top[0] + flag_w * f, top[1] + wave + flag_h * 0.06 * f))
        lower.append((top[0] + flag_w * f, top[1] + flag_h * (1 - 0.12 * f) + wave))
    canvas.polygon([*upper, *reversed(lower)], color)
    fold = [p for i, p in enumerate(upper) if i % 4 == 2]
    for p in fold:
        canvas.line(
            p,
            (p[0], p[1] + flag_h * 0.85),
            max(1.0, flag_w * 0.06),
            (*theme.shade(color, 0.8), 120),
            round_caps=False,
        )
    canvas.circle(top, max(2.0, camera.scale(0.05)), theme.shade(theme.MARKER, 1.6))
    return top
