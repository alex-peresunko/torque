"""Flat-vector drawing of terrain, runtime vehicles and editable designs.

Part painters (``paint_*``) work in screen pixels and are shared by the Run scene, the
Build scene and the toolbar icons, so a part looks the same everywhere.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Sequence
from functools import lru_cache

import pygame

from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.game.render import prims
from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.ui import theme
from torque.game.ui.widgets import draw_pill
from torque.physics.terrain import TerrainStream
from torque.physics.vehicle import Vehicle

Point = tuple[float, float]
HeightFn = Callable[[float], float]

# soil strata: (depth below the surface in metres, colour), drawn top to bottom
_STRATA = ((0.0, theme.TOPSOIL), (0.7, theme.GROUND_FILL), (2.4, theme.DEEP_SOIL))
_GRASS_M = 0.22
_DECOR_CELL_M = 0.9


# ---- ground ---------------------------------------------------------------------------------


def draw_terrain(surface: pygame.Surface, camera: Camera, terrain: TerrainStream) -> None:
    x0, x1 = camera.visible_x_range(margin_m=2.0)
    points = [p for chunk in terrain.chunks for p in chunk.points if x0 <= p[0] <= x1]
    draw_ground(surface, camera, points, terrain.generator.height)


def draw_ground(
    surface: pygame.Surface, camera: Camera, points: Sequence[Point], height: HeightFn
) -> None:
    """Grass-capped, layered soil below the polyline ``points`` (world metres)."""
    if len(points) < 2:
        return
    bottom = surface.get_height() + 10
    for depth, color in _STRATA:
        line = [camera.world_to_screen(x, y - depth) for x, y in points]
        if line[0][1] > bottom and line[-1][1] > bottom and min(p[1] for p in line) > bottom:
            continue
        prims.polygon(surface, [(line[0][0], bottom), *line, (line[-1][0], bottom)], color)

    _draw_pebbles(surface, camera, points[0][0], points[-1][0], height)

    top = [camera.world_to_screen(x, y) for x, y in points]
    under = [camera.world_to_screen(x, y - _GRASS_M) for x, y in points]
    prims.polygon(surface, [*top, *reversed(under)], theme.GRASS)
    edge = max(2.0, camera.scale(0.05))
    prims.polyline(surface, under, edge, theme.GRASS_DARK)
    prims.polyline(surface, top, max(2.0, camera.scale(0.04)), theme.GRASS_LIGHT)
    _draw_tufts(surface, camera, points[0][0], points[-1][0], height)


def _cells(x0: float, x1: float) -> range:
    return range(math.floor(x0 / _DECOR_CELL_M), math.ceil(x1 / _DECOR_CELL_M))


def _draw_pebbles(
    surface: pygame.Surface, camera: Camera, x0: float, x1: float, height: HeightFn
) -> None:
    for i in _cells(x0, x1):
        if hash01(i, 11) > 0.45:
            continue
        x = (i + hash01(i, 12)) * _DECOR_CELL_M
        depth = 0.45 + 2.2 * hash01(i, 13)
        size = camera.scale(0.05 + 0.08 * hash01(i, 14))
        cx, cy = camera.world_to_screen(x, height(x) - depth)
        if cy > surface.get_height() + size:
            continue
        rect = pygame.Rect(0, 0, round(size * 2.2), round(size * 1.4))
        rect.center = (round(cx), round(cy))
        color = theme.shade(theme.PEBBLE, 0.8 + 0.25 * hash01(i, 15) - 0.25 * (depth > 1.5))
        pygame.draw.ellipse(surface, theme.PEBBLE_DARK, rect.move(0, 2))
        pygame.draw.ellipse(surface, color, rect)


def _draw_tufts(
    surface: pygame.Surface, camera: Camera, x0: float, x1: float, height: HeightFn
) -> None:
    blade = camera.scale(0.16)
    if blade < 3:
        return
    for i in _cells(x0, x1):
        if hash01(i, 21) > 0.55:
            continue
        x = (i + hash01(i, 22)) * _DECOR_CELL_M
        bx, by = camera.world_to_screen(x, height(x))
        h = blade * (0.7 + 0.6 * hash01(i, 23))
        for k, lean in enumerate((-0.45, 0.0, 0.4)):
            color = theme.GRASS_LIGHT if k == 1 else theme.GRASS
            tip = (bx + lean * h + (k - 1) * 2, by - h * (1.0 if k == 1 else 0.75))
            prims.polygon(
                surface,
                [(bx + (k - 1) * 3 - 2, by + 1), tip, (bx + (k - 1) * 3 + 2, by + 1)],
                color,
            )


def draw_distance_markers(
    surface: pygame.Surface,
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
            prims.line(surface, a, b, max(2.0, camera.scale(0.05)), theme.shade(theme.MARKER, 1.4))
            continue
        top = _flag_post(surface, camera, x, ground, theme.FLAG if d else theme.TEXT)
        label = "START" if d == 0 else f"{d} m"
        draw_pill(surface, fonts.label, label, (top[0], top[1] - 18), theme.PANEL, alpha=200)

    if best_m is not None and best_m > 1.0:
        x = start_x + best_m
        if x0 <= x <= x1:
            top = _flag_post(surface, camera, x, terrain.generator.height(x), theme.ACCENT)
            draw_pill(
                surface,
                fonts.label,
                f"BEST {best_m:.0f} m",
                (top[0], top[1] - 18),
                theme.ACCENT,
                text_color=theme.PANEL,
            )


def _flag_post(
    surface: pygame.Surface, camera: Camera, x: float, ground: float, color: theme.Color
) -> Point:
    base = camera.world_to_screen(x, ground - 0.05)
    top = camera.world_to_screen(x, ground + 1.7)
    prims.line(surface, base, top, max(2.0, camera.scale(0.06)), theme.MARKER)
    flag_w, flag_h = camera.scale(0.6), camera.scale(0.36)
    prims.polygon(
        surface,
        [top, (top[0] + flag_w, top[1] + flag_h / 2), (top[0], top[1] + flag_h)],
        color,
    )
    return top


# ---- part painters (screen space) ----------------------------------------------------------


def _zoom(radius_px: float, reference: float) -> float:
    return max(0.5, min(2.5, radius_px / reference))


def paint_beam(
    surface: pygame.Surface,
    a: Point,
    b: Point,
    width: float,
    fill: theme.Color = theme.BEAM,
    *,
    broken: bool = False,
) -> None:
    if broken:
        prims.line(surface, a, b, max(2.0, width * 0.6), theme.BEAM_BROKEN)
        return
    prims.line(surface, a, b, width, theme.BEAM_EDGE)
    inner = width - max(2.0, width * 0.3)
    prims.line(surface, a, b, inner, fill)
    if inner >= 4:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        # shine on the upper side of the girder
        nx, ny = -dy / length, dx / length
        if ny > 0:
            nx, ny = -nx, -ny
        off = inner * 0.22
        prims.line(
            surface,
            (a[0] + nx * off, a[1] + ny * off),
            (b[0] + nx * off, b[1] + ny * off),
            max(1.0, inner * 0.18),
            theme.lerp_color(fill, theme.BEAM_SHINE, 0.7),
            round_caps=False,
        )


def paint_spring(surface: pygame.Surface, a: Point, b: Point, scale: float = 1.0) -> None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 2:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    body_end = (a[0] + dx * 0.58, a[1] + dy * 0.58)
    rod_start = (a[0] + dx * 0.45, a[1] + dy * 0.45)
    prims.line(surface, rod_start, b, max(2.0, 4 * scale), theme.SPRING_ROD)
    prims.line(surface, a, body_end, 11 * scale, theme.shade(theme.SPRING_BODY, 0.7))
    prims.line(surface, a, body_end, 7 * scale, theme.SPRING_BODY)

    coils = max(5, round(length / (9 * scale)))
    amplitude = 8.0 * scale
    lead = 0.08
    points: list[Point] = [a]
    for i in range(coils + 1):
        t = lead + (1 - 2 * lead) * i / coils
        side = 0.0 if i in (0, coils) else (amplitude if i % 2 else -amplitude)
        points.append((a[0] + dx * t + nx * side, a[1] + dy * t + ny * side))
    points.append(b)
    prims.polyline(surface, points, max(2.0, 2.6 * scale), theme.SPRING)


def paint_wheel(
    surface: pygame.Surface,
    center: Point,
    radius_px: float,
    angle: float,
    *,
    driven: bool,
    hub: bool = True,
) -> None:
    r = max(4.0, radius_px)
    prims.circle(surface, center, r, theme.WHEEL)
    # tread blocks rotate with the tyre
    treads = 16
    tread_w = max(2.0, r * 0.14)
    for k in range(treads):
        a = angle + k * math.tau / treads
        c, s = math.cos(a), math.sin(a)
        p0 = (center[0] + c * r * 0.84, center[1] - s * r * 0.84)
        p1 = (center[0] + c * r * 0.99, center[1] - s * r * 0.99)
        prims.line(surface, p0, p1, tread_w, theme.WHEEL_TREAD, round_caps=False)
    rim_r = r * 0.62
    prims.circle(
        surface,
        center,
        rim_r,
        theme.WHEEL_RIM,
        outline=theme.WHEEL_HUB,
        outline_width=max(2, round(r * 0.06)),
    )
    spoke_w = max(2.0, r * 0.08)
    for k in range(5):
        a = angle + k * math.tau / 5
        end = (center[0] + math.cos(a) * rim_r * 0.82, center[1] - math.sin(a) * rim_r * 0.82)
        prims.line(surface, center, end, spoke_w, theme.WHEEL_HUB)
    if hub:
        paint_hub(surface, center, r, angle, driven=driven)


def paint_hub(
    surface: pygame.Surface, center: Point, radius_px: float, angle: float, *, driven: bool
) -> None:
    """Axle cap drawn over the beams that meet at a wheel."""
    r = max(4.0, radius_px)
    if driven:
        teeth = 8
        outer, inner = r * 0.3, r * 0.22
        gear: list[Point] = []
        for k in range(teeth * 2):
            a = angle + k * math.pi / teeth
            rr = outer if k % 2 == 0 else inner
            gear.append((center[0] + math.cos(a) * rr, center[1] - math.sin(a) * rr))
        prims.polygon(surface, gear, theme.ACCENT)
        prims.circle(surface, center, r * 0.13, theme.ACCENT_DARK)
    else:
        prims.circle(
            surface,
            center,
            r * 0.18,
            theme.WHEEL_HUB,
            outline=theme.shade(theme.WHEEL_HUB, 0.7),
            outline_width=2,
        )


def paint_node(surface: pygame.Surface, center: Point, radius_px: float) -> None:
    r = max(3.0, radius_px)
    prims.circle(
        surface,
        center,
        r,
        theme.NODE,
        outline=theme.NODE_EDGE,
        outline_width=max(2, round(r * 0.3)),
    )
    if r >= 5:
        prims.circle(
            surface, (center[0] - r * 0.15, center[1] - r * 0.15), r * 0.25, theme.HIGHLIGHT
        )


def paint_ballast(
    surface: pygame.Surface, center: Point, radius_px: float, units: int, angle: float = 0.0
) -> None:
    half = max(4.0, radius_px)
    corners = [
        prims.rotated(center, (sx * half, sy * half), angle)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    prims.polygon(surface, corners, theme.BALLAST_EDGE)
    inset = max(2.0, half * 0.22)
    inner = [
        prims.rotated(center, (sx * (half - inset), sy * (half - inset)), angle)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    prims.polygon(surface, inner, theme.BALLAST)
    # weight plates: one stripe per unit
    for k in range(units):
        t = (k + 1) / (units + 1) * 2 - 1
        p0 = prims.rotated(center, (-(half - inset) * 0.8, t * (half - inset)), angle)
        p1 = prims.rotated(center, ((half - inset) * 0.8, t * (half - inset)), angle)
        prims.line(
            surface,
            p0,
            p1,
            max(1.0, half * 0.09),
            theme.shade(theme.BALLAST, 1.25),
            round_caps=False,
        )


def paint_core(surface: pygame.Surface, center: Point, radius_px: float, angle: float) -> None:
    r = max(5.0, radius_px)
    prims.circle(
        surface,
        center,
        r,
        theme.CORE,
        outline=theme.CORE_DARK,
        outline_width=max(2, round(r * 0.14)),
    )
    # helmet stripe across the top
    prims.line(
        surface,
        prims.rotated(center, (-r * 0.15, -r * 0.92), angle),
        prims.rotated(center, (-r * 0.15, r * 0.92), angle),
        max(2.0, r * 0.18),
        theme.shade(theme.CORE, 1.3),
        round_caps=False,
    )
    visor_c = prims.rotated(center, (r * 0.36, -r * 0.08), angle)
    prims.circle(surface, visor_c, r * 0.46, theme.VISOR)
    shine = prims.rotated(center, (r * 0.46, -r * 0.24), angle)
    prims.circle(surface, shine, r * 0.13, theme.VISOR_SHINE)


@lru_cache(maxsize=64)
def _shadow_ellipse(width: int, height: int) -> pygame.Surface:
    blur = max(2, height // 2)
    surf = pygame.Surface((width + 4 * blur, height + 4 * blur), pygame.SRCALPHA)
    pygame.draw.ellipse(surf, (10, 16, 24, 110), (2 * blur, 2 * blur, width, height))
    return pygame.transform.gaussian_blur(surf, blur)


def _draw_contact_shadow(
    surface: pygame.Surface,
    camera: Camera,
    *,
    x: float,
    y_bottom: float,
    half_w: float,
    height: HeightFn,
) -> None:
    ground = height(x)
    gap = y_bottom - ground
    if gap > 3.0:
        return
    fade = max(0.0, 1.0 - gap / 3.0)
    w = max(4, round(camera.scale(half_w * 2 * (1.0 + 0.3 * gap))))
    h = max(3, round(camera.scale(0.16)))
    image = _shadow_ellipse(w // 4 * 4, h)
    cx, cy = camera.world_to_screen(x, ground)
    image.set_alpha(round(255 * fade))
    surface.blit(image, image.get_rect(center=(round(cx), round(cy))))


# ---- runtime vehicle -----------------------------------------------------------------------


def draw_vehicle(
    surface: pygame.Surface,
    camera: Camera,
    vehicle: Vehicle,
    height: HeightFn | None = None,
) -> None:
    zoom = _zoom(camera.ppm, 60.0)
    if height is not None:
        for wheel in vehicle.wheels.values():
            p = wheel.body.position
            r = wheel.shape.radius
            _draw_contact_shadow(surface, camera, x=p.x, y_bottom=p.y - r, half_w=r, height=height)

    for wheel in vehicle.wheels.values():
        wp = wheel.body.position
        paint_wheel(
            surface,
            camera.world_to_screen(wp.x, wp.y),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
            hub=False,
        )

    beam_w = max(5.0, camera.scale(DEFAULT_CATALOG.beam.thickness * 2.8))
    for link in vehicle.links.values():
        if link.shape is None and not link.broken:
            pa = vehicle.nodes[link.node_a].body.position
            pb = vehicle.nodes[link.node_b].body.position
            paint_spring(surface, camera.world_to_screen(*pa), camera.world_to_screen(*pb), zoom)
    for link in vehicle.links.values():
        if link.shape is not None and link.body is not None:
            a = camera.world_to_screen(*link.body.local_to_world(link.shape.a))
            b = camera.world_to_screen(*link.body.local_to_world(link.shape.b))
            paint_beam(surface, a, b, beam_w, theme.stress_color(link.stress), broken=link.broken)

    wheel_nodes = {w.node_id for w in vehicle.wheels.values() if not w.detached}
    for wheel in vehicle.wheels.values():
        wp = wheel.body.position
        paint_hub(
            surface,
            camera.world_to_screen(wp.x, wp.y),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
        )

    for node in vehicle.nodes.values():
        if node.node_id in wheel_nodes and not node.is_core and not node.ballast:
            continue
        p = node.body.position
        center = camera.world_to_screen(p.x, p.y)
        radius = camera.scale(node.shape.radius)
        if node.is_core:
            paint_core(surface, center, radius, node.body.angle)
        elif node.ballast:
            paint_ballast(surface, center, radius, node.ballast, node.body.angle)
        else:
            paint_node(surface, center, radius)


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
    zoom = _zoom(camera.ppm, 60.0)
    for wheel in design.wheels:
        n = design.node(wheel.node)
        motor = wheel.kind is WheelKind.MOTOR
        radius = catalog.motor_wheel.radius if motor else catalog.wheel.radius
        paint_wheel(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=motor,
            hub=False,
        )

    beam_w = max(5.0, camera.scale(catalog.beam.thickness * 2.8))
    for kind in (LinkKind.SPRING, LinkKind.BEAM):
        for link in design.links:
            if link.kind is not kind:
                continue
            a, b = design.node(link.a), design.node(link.b)
            pa, pb = camera.world_to_screen(a.x, a.y), camera.world_to_screen(b.x, b.y)
            if link.id in bad_links:
                prims.line(surface, pa, pb, beam_w + 8, (*theme.ERROR, 120))
            if kind is LinkKind.BEAM:
                paint_beam(surface, pa, pb, beam_w)
            else:
                paint_spring(surface, pa, pb, zoom)

    wheel_kinds = {w.node: w.kind for w in design.wheels}
    for node_id, wheel_kind in wheel_kinds.items():
        n = design.node(node_id)
        radius = (
            catalog.motor_wheel.radius if wheel_kind is WheelKind.MOTOR else catalog.wheel.radius
        )
        paint_hub(
            surface,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=wheel_kind is WheelKind.MOTOR,
        )

    for n in design.nodes:
        radius = catalog.core.radius if n.is_core else catalog.node.radius + 0.03 * n.ballast
        center = camera.world_to_screen(n.x, n.y)
        r_px = camera.scale(radius)
        if n.is_core:
            paint_core(surface, center, r_px, 0.0)
        elif n.ballast:
            paint_ballast(surface, center, r_px, n.ballast)
        elif n.id not in wheel_kinds:
            paint_node(surface, center, r_px)
        highlight: theme.Color | None = None
        if n.id in bad_nodes:
            highlight = theme.ERROR
        elif n.id == selected_node:
            highlight = theme.ACCENT
        elif n.id == hover_node:
            highlight = theme.HIGHLIGHT
        if highlight is not None:
            ring_r = max(r_px, 5) + 5
            prims.circle(surface, center, ring_r + 2, (*highlight, 60))
            prims.ring(surface, center, ring_r, highlight)
            prims.ring(surface, center, ring_r + 1, highlight)
