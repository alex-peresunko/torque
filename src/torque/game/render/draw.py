"""Primitive drawing of terrain, runtime vehicles and editable designs."""

from __future__ import annotations

import math
from collections.abc import Collection

import pygame

from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.game.render.camera import Camera
from torque.game.ui import theme
from torque.physics.terrain import TerrainStream
from torque.physics.vehicle import Vehicle

Point = tuple[float, float]


def make_sky(size: tuple[int, int]) -> pygame.Surface:
    surface = pygame.Surface(size)
    height = size[1]
    for y in range(height):
        color = theme.lerp_color(theme.SKY_TOP, theme.SKY_BOTTOM, y / max(1, height - 1))
        pygame.draw.line(surface, color, (0, y), (size[0], y))
    return surface


def draw_terrain(surface: pygame.Surface, camera: Camera, terrain: TerrainStream) -> None:
    x0, x1 = camera.visible_x_range()
    points = [p for chunk in terrain.chunks for p in chunk.points if x0 <= p[0] <= x1]
    if len(points) < 2:
        return
    screen = [camera.world_to_screen(x, y) for x, y in points]
    bottom = surface.get_height() + 10
    polygon = [(screen[0][0], bottom), *screen, (screen[-1][0], bottom)]
    pygame.draw.polygon(surface, theme.GROUND_FILL, polygon)
    pygame.draw.lines(surface, theme.GROUND_EDGE, False, screen, max(2, round(camera.scale(0.08))))


def draw_distance_markers(
    surface: pygame.Surface,
    camera: Camera,
    terrain: TerrainStream,
    font: pygame.font.Font,
    start_x: float,
) -> None:
    x0, x1 = camera.visible_x_range()
    step = 10
    first = math.ceil((x0 - start_x) / step) * step
    for d in range(max(0, first), int(x1 - start_x) + 1, step):
        x = start_x + d
        ground = terrain.generator.height(x)
        bx, by = camera.world_to_screen(x, ground)
        _, ty = camera.world_to_screen(x, ground + (1.2 if d % 50 == 0 else 0.6))
        pygame.draw.line(surface, theme.MARKER, (bx, by), (bx, ty), 2)
        if d % 50 == 0:
            label = font.render(f"{d} m", True, theme.MARKER)
            surface.blit(label, (bx - label.get_width() / 2, ty - label.get_height() - 2))


# ---- runtime vehicle -----------------------------------------------------------------------


def draw_vehicle(surface: pygame.Surface, camera: Camera, vehicle: Vehicle) -> None:
    for link in vehicle.links.values():
        if link.shape is not None and link.body is not None:
            a = camera.world_to_screen(*link.body.local_to_world(link.shape.a))
            b = camera.world_to_screen(*link.body.local_to_world(link.shape.b))
            color = theme.BEAM_BROKEN if link.broken else theme.stress_color(link.stress)
            width = max(3, round(camera.scale(link.shape.radius * 2.4)))
            pygame.draw.line(surface, color, a, b, width)
        elif not link.broken:
            pa = vehicle.nodes[link.node_a].body.position
            pb = vehicle.nodes[link.node_b].body.position
            _draw_spring(
                surface, camera.world_to_screen(*pa), camera.world_to_screen(*pb), link.rest_length
            )

    for wheel in vehicle.wheels.values():
        center = wheel.body.position
        _draw_wheel(
            surface,
            camera.world_to_screen(center.x, center.y),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
        )

    for node in vehicle.nodes.values():
        p = node.body.position
        _draw_node(
            surface,
            camera.world_to_screen(p.x, p.y),
            camera.scale(node.shape.radius),
            is_core=node.is_core,
            ballast=node.ballast,
            angle=node.body.angle,
        )


def _draw_spring(surface: pygame.Surface, a: Point, b: Point, rest_length_m: float) -> None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    coils = max(4, round(rest_length_m * 6))
    amplitude = 6.0
    points = [a]
    lead = 0.12
    for i in range(coils + 1):
        t = lead + (1 - 2 * lead) * i / coils
        side = 0.0 if i in (0, coils) else (amplitude if i % 2 else -amplitude)
        points.append((a[0] + dx * t + nx * side, a[1] + dy * t + ny * side))
    points.append(b)
    pygame.draw.lines(surface, theme.SPRING, False, points, 3)


def _draw_wheel(
    surface: pygame.Surface, center: Point, radius_px: float, angle: float, *, driven: bool
) -> None:
    r = max(3, round(radius_px))
    pygame.draw.circle(surface, theme.WHEEL, center, r)
    pygame.draw.circle(surface, theme.WHEEL_RIM, center, r, max(2, r // 8))
    for k in range(3):
        a = angle + k * 2 * math.pi / 3
        # screen y is flipped, so negate the sine
        end = (center[0] + math.cos(a) * r * 0.85, center[1] - math.sin(a) * r * 0.85)
        pygame.draw.line(surface, theme.WHEEL_RIM, center, end, 2)
    hub = max(4, r // 3)
    pygame.draw.circle(surface, theme.MOTOR_HUB if driven else theme.WHEEL_RIM, center, hub)


def _draw_node(
    surface: pygame.Surface,
    center: Point,
    radius_px: float,
    *,
    is_core: bool,
    ballast: int,
    angle: float = 0.0,
    highlight: theme.Color | None = None,
) -> None:
    r = max(4, round(radius_px))
    if is_core:
        pygame.draw.circle(surface, theme.CORE, center, r)
        pygame.draw.circle(surface, theme.NODE_EDGE, center, r, 2)
        # little visor so you can see the driver tumble
        eye = (center[0] + math.cos(angle) * r * 0.45, center[1] - math.sin(angle) * r * 0.45)
        pygame.draw.circle(surface, theme.NODE_EDGE, eye, max(2, r // 4))
    else:
        color = theme.BALLAST if ballast else theme.NODE
        pygame.draw.circle(surface, color, center, r)
        pygame.draw.circle(surface, theme.NODE_EDGE, center, r, 2)
    if highlight is not None:
        pygame.draw.circle(surface, highlight, center, r + 4, 2)


# ---- editable design ------------------------------------------------------------------------


def draw_design(
    surface: pygame.Surface,
    camera: Camera,
    design: VehicleDesign,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    bad_nodes: Collection[int] = (),
    bad_links: Collection[int] = (),
    hover_node: int | None = None,
    selected_node: int | None = None,
) -> None:
    for link in design.links:
        a, b = design.node(link.a), design.node(link.b)
        pa, pb = camera.world_to_screen(a.x, a.y), camera.world_to_screen(b.x, b.y)
        if link.kind is LinkKind.BEAM:
            color = theme.ERROR if link.id in bad_links else theme.BEAM
            width = max(3, round(camera.scale(catalog.beam.thickness * 2.4)))
            pygame.draw.line(surface, color, pa, pb, width)
        else:
            _draw_spring(surface, pa, pb, design.link_length(link))
            if link.id in bad_links:
                pygame.draw.line(surface, theme.ERROR, pa, pb, 2)

    for wheel in design.wheels:
        n = design.node(wheel.node)
        motor = wheel.kind is WheelKind.MOTOR
        radius = catalog.motor_wheel.radius if motor else catalog.wheel.radius
        _draw_wheel(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=motor,
        )

    for n in design.nodes:
        radius = catalog.core.radius if n.is_core else catalog.node.radius + 0.03 * n.ballast
        highlight = None
        if n.id in bad_nodes:
            highlight = theme.ERROR
        elif n.id == selected_node:
            highlight = theme.ACCENT
        elif n.id == hover_node:
            highlight = theme.HIGHLIGHT
        _draw_node(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            is_core=n.is_core,
            ballast=n.ballast,
            highlight=highlight,
        )
