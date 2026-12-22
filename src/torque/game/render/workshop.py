"""Build mode's stage: a workshop deck at blue hour, looking out over the hills.

The landscape is the run's own :class:`Backdrop` in the workshop's light, slowly drifting. In
front of it stands a polished deck that mirrors the vehicle, and the build area hangs over it
as a hologram.
"""

from __future__ import annotations

import pygame

from torque.domain.design import VehicleDesign, wheel_radius
from torque.domain.parts import Catalog
from torque.game.render.backdrop import Backdrop, sun_position
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.moods import WORKSHOP
from torque.game.ui import theme

SEED = 11
_PAN_PX_S = 9.0
"""How fast the view outside drifts by."""
_FLOOR_TOP: theme.Color = (46, 58, 88)
_FLOOR_LOW: theme.Color = (12, 15, 28)
_LIGHT_STRIP: theme.Color = (120, 214, 255)
_HOLO: theme.Color = (64, 150, 255)
_TILE_M = 1.0


def draw_backdrop(canvas: Canvas, backdrop: Backdrop) -> None:
    """The hills outside, dimmed so the work in front stands out."""
    w, h = canvas.get_size()
    camera = Camera((0, 0, w, h), 60.0, center=(backdrop.time * _PAN_PX_S / 60.0, 1.5))
    backdrop.draw(canvas, camera, theme.HILLS_SCENERY, mood=WORKSHOP)
    canvas.gradient_strip(
        [(0.0, 0.0), (float(w), 0.0)],
        [(0.0, float(h)), (float(w), float(h))],
        (10, 14, 34, 120),
        (10, 14, 34, 60),
    )


def draw_floor(canvas: Canvas, camera: Camera) -> None:
    """The deck: polished plates running away under the vehicle, with a light along its edge."""
    left, top, width, height = camera.viewport
    _, edge = camera.world_to_screen(0.0, 0.0)
    right, bottom = float(left + width), float(top + height)
    if edge >= bottom:
        return
    line = [(float(left), edge), (right, edge)]
    canvas.gradient_strip(line, [(float(left), bottom), (right, bottom)], _FLOOR_TOP, _FLOOR_LOW)
    # seams between the plates, fanning out toward the viewer
    middle = left + width / 2
    x0, x1 = camera.visible_x_range(margin_m=0.0)
    seam = theme.shade(_FLOOR_LOW, 1.03)
    spread = 1.0 + 1.6 * (bottom - edge) / max(1.0, height * 0.3)
    for k in range(int(x0 / _TILE_M) - 1, int(x1 / _TILE_M) + 2):
        x, _ = camera.world_to_screen(k * _TILE_M, 0.0)
        canvas.hairline((x, edge), (middle + (x - middle) * spread, bottom), seam)
    y, step = edge, camera.scale(0.16)
    while y + step < bottom:
        y += step
        step *= 1.75
        canvas.hairline((float(left), round(y)), (right, round(y)), seam)


def draw_hologram(canvas: Canvas, area: pygame.Rect) -> None:
    """The build area: a pane of blue light, brightest where it meets the deck."""
    x0, x1 = float(area.left), float(area.right)
    top, bottom = float(area.top), float(area.bottom)
    deep = theme.shade(theme.BUILD_AREA, 0.62)
    canvas.gradient_strip(
        [(x0, top), (x1, top)], [(x0, bottom), (x1, bottom)], (*deep, 150), (*deep, 205)
    )
    canvas.gradient_strip(
        [(x0, bottom - area.height * 0.45), (x1, bottom - area.height * 0.45)],
        [(x0, bottom), (x1, bottom)],
        (*_HOLO, 0),
        (*_HOLO, 62),
    )


def grid_color(canvas: Canvas, *, major: bool) -> theme.Color | theme.RGBA:
    if not canvas.rich:
        return theme.BUILD_GRID_MAJOR if major else theme.BUILD_GRID
    return (*theme.BUILD_AREA_EDGE, 105 if major else 40)


def draw_shadows(canvas: Canvas, camera: Camera, design: VehicleDesign, catalog: Catalog) -> None:
    """Soft shadows on the deck under every wheel standing on it."""
    for wheel in design.wheels:
        node = design.node(wheel.node)
        radius = wheel_radius(wheel, catalog)
        gap = node.y - radius
        if gap > 1.5:
            continue
        x, y = camera.world_to_screen(node.x, 0.0)
        half = camera.scale(radius * (1.0 + 0.4 * max(0.0, gap)))
        shadow = pygame.FRect(0, 0, half * 2.0, camera.scale(0.16))
        shadow.center = (x, y + 2)
        alpha = round(130 * (1.0 - max(0.0, gap) / 1.5))
        canvas.ellipse(shadow, (4, 6, 14, alpha // 2))
        canvas.ellipse(shadow.inflate(-half * 0.6, -shadow.height * 0.4), (4, 6, 14, alpha))


def draw_reflection(canvas: Canvas, camera: Camera) -> None:
    """The vehicle mirrored in the deck, and the strip of light along its edge."""
    left, top, width, height = camera.viewport
    _, edge = camera.world_to_screen(0.0, 0.0)
    right, bottom = float(left + width), float(top + height)
    if edge >= bottom:
        return
    line = [(float(left), edge), (right, edge)]
    canvas.mirror(
        line,
        [(float(left), bottom), (right, bottom)],
        alpha=150,
        fade=camera.scale(1.5),
        ripple=0.0,
        time=0.0,
    )
    for reach, alpha in ((16.0, 70), (5.0, 110)) if canvas.rich else ():
        canvas.gradient_strip(
            line, [(x, y + reach) for x, y in line], (*_LIGHT_STRIP, alpha), (*_LIGHT_STRIP, 0)
        )
        canvas.gradient_strip(
            [(x, y - reach) for x, y in line], line, (*_LIGHT_STRIP, 0), (*_LIGHT_STRIP, alpha)
        )
    y = round(edge)
    canvas.hairline((float(left), y), (right, y), theme.shade(_LIGHT_STRIP, 1.5), 2)


def finish(canvas: Canvas) -> None:
    canvas.post_process(sun_position(canvas.get_size(), WORKSHOP), WORKSHOP)
