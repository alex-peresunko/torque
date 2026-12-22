"""Whole vehicles, put together from the part painters: running ones and editable designs."""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Sequence
from functools import lru_cache

import pygame

from torque.domain.design import LinkKind, VehicleDesign, WheelKind, wheel_radius
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.parts import (
    Squash,
    paint_balloon,
    paint_beam,
    paint_bungee,
    paint_core,
    paint_gyro,
    paint_hinge,
    paint_hub,
    paint_load,
    paint_node,
    paint_piston,
    paint_rocket_tag,
    paint_rope,
    paint_skid,
    paint_spring,
    paint_thruster,
    paint_wheel,
    paint_wing,
    part_zoom,
)
from torque.game.ui import theme
from torque.physics.factory import VehicleFactory
from torque.physics.vehicle import LinkPart, Vehicle, WheelPart

Point = tuple[float, float]
HeightFn = Callable[[float], float]


def _axle_position(vehicle: Vehicle, wheel: WheelPart) -> Point:
    """Where a wheel is drawn: fixed on its node while attached. The physics lets the tyre
    give between them; that shows only as the tyre flattening on the ground."""
    body = wheel.body if wheel.detached else vehicle.nodes[wheel.node_id].body
    return (body.position.x, body.position.y)


def _tyre_squash(camera: Camera, vehicle: Vehicle, wheel: WheelPart) -> Squash | None:
    """How far a wheel drawn on its node presses past the ground its tyre rests on, measured
    along the contact normal so the patch lies flat on the ground."""
    if wheel.detached:
        return None
    normals: list[tuple[float, float]] = []
    wheel.body.each_arbiter(lambda arbiter: normals.append(tuple(arbiter.contact_point_set.normal)))
    if not normals:
        return None
    gx = sum(n[0] for n in normals)
    gy = sum(n[1] for n in normals)
    length = math.hypot(gx, gy)
    if length < 1e-9:
        return None
    gx, gy = gx / length, gy / length  # world, from the wheel toward the ground
    node = vehicle.nodes[wheel.node_id].body.position
    offset = node - wheel.body.position
    depth = camera.scale(offset.x * gx + offset.y * gy)
    if depth <= 0.0:
        return None
    return (gx, -gy), depth


@lru_cache(maxsize=64)
def _shadow_ellipse(width: int, height: int) -> pygame.Surface:
    blur = max(2, height // 2)
    surf = pygame.Surface((width + 4 * blur, height + 4 * blur), pygame.SRCALPHA)
    pygame.draw.ellipse(surf, (10, 16, 24, 110), (2 * blur, 2 * blur, width, height))
    return pygame.transform.gaussian_blur(surf, blur)


def _draw_contact_shadow(
    canvas: Canvas,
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
    canvas.image(image, (cx, cy), anchor="center", alpha=round(255 * fade))


# ---- links, shared by the design and the runtime vehicle ------------------------------------

_LINK_ORDER = (
    LinkKind.ROPE,
    LinkKind.BUNGEE,
    LinkKind.SPRING,
    LinkKind.PISTON,
    LinkKind.BEAM,
    LinkKind.SKID,
    LinkKind.WING,
)
"""Draw order: cables and shocks behind, plates in front."""
_PISTON_CYLINDER = 0.55
"""Cylinder length as a fraction of the piston's build length."""
_THRUSTER_HALF_M = 0.3
_HINGE_RADIUS_M = 0.17
_GYRO_RADIUS_M = 0.2
_GYRO_AT = 0.28
"""Where a gyro sits along its link (from end ``a``), clear of a thruster at the middle."""


def _gyro_spin() -> float:
    return pygame.time.get_ticks() / 1000 * 9.0


def _balloon_color(balloon_id: int) -> theme.Color:
    return theme.BALLOONS[balloon_id % len(theme.BALLOONS)]


def _balloon_center(anchor: Point, velocity: Point, catalog: Catalog) -> Point:
    """World centre of a balloon over its node, leaning back against the node's motion."""
    spec = catalog.balloon
    lx, ly = -velocity[0] * 0.08, 1.0 - velocity[1] * 0.04
    n = math.hypot(lx, ly) or 1.0
    reach = spec.string_m + spec.radius_m
    return (anchor[0] + lx / n * reach, anchor[1] + max(0.2, ly / n) * reach)


def _paint_balloons(
    canvas: Canvas,
    camera: Camera,
    balloons: Sequence[tuple[int, Point, Point]],
    catalog: Catalog,
) -> None:
    """Each balloon given as ``(id, node position, node velocity)`` in world units."""
    for balloon_id, anchor, velocity in balloons:
        center = _balloon_center(anchor, velocity, catalog)
        paint_balloon(
            canvas,
            camera.world_to_screen(*anchor),
            camera.world_to_screen(*center),
            camera.scale(catalog.balloon.radius_m),
            _balloon_color(balloon_id),
        )


def _link_width(kind: LinkKind, camera: Camera, catalog: Catalog) -> float:
    match kind:
        case LinkKind.SKID:
            return max(7.0, camera.scale(catalog.skid.thickness * 2.2))
        case LinkKind.WING:
            return max(4.0, camera.scale(catalog.wing.thickness * 2.0))
        case _:
            return max(5.0, camera.scale(catalog.beam.thickness * 2.8))


_FLUTTER_M = 0.07
_BOW_FROM = 0.3
"""A squeezed long beam visibly bows from this share of the push that folds it."""
_BOW = 0.05
"""How far its middle bends aside just before it folds, as a share of its length."""
_FOLD = 0.14
"""How far the kink of a folded beam stands out, as a share of its length."""
"""How far a fluttering wing's trailing end swings at its worst, in metres."""
_FLUTTER_HZ = 17.0


def _shaken(ends: tuple[Point, Point], amount_px: float, seed: int) -> tuple[Point, Point]:
    """A fluttering wing: its trailing end buzzes across the span."""
    (ax, ay), (bx, by) = ends
    length = math.hypot(bx - ax, by - ay)
    if length < 1.0:
        return ends
    t = pygame.time.get_ticks() / 1000.0
    swing = amount_px * math.sin(math.tau * _FLUTTER_HZ * t + seed)
    nx, ny = -(by - ay) / length, (bx - ax) / length
    return (ax - nx * swing * 0.3, ay - ny * swing * 0.3), (bx + nx * swing, by + ny * swing)


def _paint_link(
    canvas: Canvas,
    kind: LinkKind,
    ends: tuple[Point, Point],
    *,
    width: float,
    zoom: float,
    rest_px: float,
    stress: float = 0.0,
    broken: bool = False,
    bow: float = 0.0,
) -> None:
    a, b = ends
    if broken:
        paint_beam(canvas, a, b, width, broken=True, bow=bow)
        return
    match kind:
        case LinkKind.BEAM:
            paint_beam(canvas, a, b, width, theme.stress_color(stress), bow=bow)
        case LinkKind.SKID:
            paint_skid(canvas, a, b, width, theme.stress_color(stress, theme.SKID))
        case LinkKind.WING:
            paint_wing(canvas, a, b, width, theme.stress_color(stress, theme.WING))
        case LinkKind.SPRING:
            paint_spring(canvas, a, b, zoom)
        case LinkKind.ROPE:
            paint_rope(canvas, a, b, rest_px, zoom)
        case LinkKind.BUNGEE:
            paint_bungee(canvas, a, b, rest_px, zoom)
        case LinkKind.PISTON:
            paint_piston(canvas, a, b, rest_px * _PISTON_CYLINDER, zoom)


def _bow_m(link: LinkPart) -> float:
    """How far a long beam's middle bends aside (m): more and more as a push nears folding it."""
    if link.buckled:
        return _FOLD * link.rest_length
    share = link.push / link.buckle_force
    if link.broken or share <= _BOW_FROM:
        return 0.0
    return _BOW * link.rest_length * min(1.0, (share - _BOW_FROM) / (1.0 - _BOW_FROM)) ** 2


# ---- runtime vehicle -----------------------------------------------------------------------


def draw_vehicle(
    canvas: Canvas,
    camera: Camera,
    vehicle: Vehicle,
    height: HeightFn | None = None,
    *,
    font: pygame.font.Font | None = None,
) -> None:
    """The vehicle as it is now; with ``font``, numbered tags on its rockets when it has
    more than one."""
    zoom = part_zoom(camera.ppm, 60.0)
    _draw_vehicle_balloons(canvas, camera, vehicle)
    if height is not None:
        for wheel in vehicle.wheels.values():
            p = wheel.body.position
            r = wheel.shape.radius
            _draw_contact_shadow(canvas, camera, x=p.x, y_bottom=p.y - r, half_w=r, height=height)

    for wheel in vehicle.wheels.values():
        ax, ay = _axle_position(vehicle, wheel)
        paint_wheel(
            canvas,
            camera.world_to_screen(ax, ay),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
            hub=False,
            squash=_tyre_squash(camera, vehicle, wheel),
        )

    for kind in _LINK_ORDER:
        for link in vehicle.links.values():
            if link.kind is not kind:
                continue
            if link.shape is not None and link.body is not None:
                a = link.body.local_to_world(link.shape.a)
                b = link.body.local_to_world(link.shape.b)
            elif link.broken:
                continue  # body-less links simply vanish
            else:
                a = vehicle.nodes[link.node_a].body.position
                b = vehicle.nodes[link.node_b].body.position
            ends = (camera.world_to_screen(*a), camera.world_to_screen(*b))
            if link.shake > 0.0:
                ends = _shaken(ends, link.shake * camera.scale(_FLUTTER_M), link.link_id)
            _paint_link(
                canvas,
                kind,
                ends,
                width=_link_width(kind, camera, DEFAULT_CATALOG),
                zoom=zoom,
                rest_px=camera.scale(link.rest_length),
                stress=link.stress,
                broken=link.broken,
                bow=camera.scale(_bow_m(link)),
            )

    flicker = hash01(pygame.time.get_ticks() // 40, 7)
    for t in vehicle.thrusters.values():
        link = vehicle.links[t.link_id]
        if link.shape is None or link.body is None or link.broken:
            continue
        tag = paint_thruster(
            canvas,
            camera.world_to_screen(*link.body.local_to_world(link.shape.a)),
            camera.world_to_screen(*link.body.local_to_world(link.shape.b)),
            max(8.0, camera.scale(_THRUSTER_HALF_M)),
            toward_b=t.direction > 0,
            firing=t.firing,
            flicker=flicker,
            spent=t.spent,
        )
        if font is not None and len(vehicle.thrusters) > 1:
            paint_rocket_tag(canvas, font, tag, t.number, used=t.lit)

    _draw_vehicle_gyros(canvas, camera, vehicle)

    wheel_nodes = {w.node_id for w in vehicle.wheels.values() if not w.detached}
    for wheel in vehicle.wheels.values():
        ax, ay = _axle_position(vehicle, wheel)
        paint_hub(
            canvas,
            camera.world_to_screen(ax, ay),
            camera.scale(wheel.shape.radius),
            wheel.body.angle,
            driven=wheel.motor is not None,
        )

    hinge_nodes = {h.node_id for h in vehicle.hinges.values() if h.active}
    for h in vehicle.hinges.values():
        if not h.active:
            continue
        p = vehicle.nodes[h.node_id].body.position
        paint_hinge(
            canvas,
            camera.world_to_screen(p.x, p.y),
            camera.scale(_HINGE_RADIUS_M),
            clockwise=h.swing < 0,
            on=vehicle.actuators_on,
        )

    for node in vehicle.nodes.values():
        heavy = node.ballast or node.batteries
        if node.node_id in wheel_nodes | hinge_nodes and not node.is_core and not heavy:
            continue
        p = node.body.position
        center = camera.world_to_screen(p.x, p.y)
        radius = camera.scale(node.shape.radius)
        if node.is_core:
            paint_core(canvas, center, radius, node.body.angle)
        elif not paint_load(
            canvas,
            center,
            radius,
            (node.ballast, node.batteries),
            angle=node.body.angle,
            charge=vehicle.energy_fraction,
        ):
            paint_node(canvas, center, radius)


def _draw_vehicle_balloons(canvas: Canvas, camera: Camera, vehicle: Vehicle) -> None:
    balloons: list[tuple[int, Point, Point]] = []
    for balloon in vehicle.balloons.values():
        body = vehicle.nodes[balloon.node_id].body
        p, v = body.position, body.velocity
        wx, wy = vehicle.air.at(p.y)  # balloons lean with the air flowing past them
        balloons.append((balloon.balloon_id, (p.x, p.y), (v.x - wx, v.y - wy)))
    _paint_balloons(canvas, camera, balloons, DEFAULT_CATALOG)


def _draw_vehicle_gyros(canvas: Canvas, camera: Camera, vehicle: Vehicle) -> None:
    spin = _gyro_spin()
    for g in vehicle.gyros.values():
        link = vehicle.links[g.link_id]
        if not g.active or link.shape is None or link.body is None:
            continue
        a, b = link.shape.a, link.shape.b
        local = (a.x + (b.x - a.x) * _GYRO_AT, a.y + (b.y - a.y) * _GYRO_AT)
        paint_gyro(
            canvas,
            camera.world_to_screen(*link.body.local_to_world(local)),
            camera.scale(_GYRO_RADIUS_M),
            spin,
            g.effort,
        )


# ---- editable design ------------------------------------------------------------------------


def draw_design(
    canvas: Canvas,
    camera: Camera,
    design: VehicleDesign,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    bad_nodes: Collection[int] = (),
    bad_links: Collection[int] = (),
    hover_node: int | None = None,
    selected_node: int | None = None,
    font: pygame.font.Font | None = None,
) -> None:
    zoom = part_zoom(camera.ppm, 60.0)
    balloons: list[tuple[int, Point, Point]] = []
    for balloon in design.balloons:
        n = design.node(balloon.node)
        balloons.append((balloon.id, (n.x, n.y), (0.0, 0.0)))
    _paint_balloons(canvas, camera, balloons, catalog)
    for wheel in design.wheels:
        n = design.node(wheel.node)
        motor = wheel.kind is WheelKind.MOTOR
        radius = wheel_radius(wheel, catalog)
        paint_wheel(
            canvas,
            camera.world_to_screen(n.x, n.y),
            camera.scale(radius),
            math.pi / 2,
            driven=motor,
            hub=False,
        )

    for kind in _LINK_ORDER:
        width = _link_width(kind, camera, catalog)
        for link in design.links:
            if link.kind is not kind:
                continue
            a, b = design.node(link.a), design.node(link.b)
            pa, pb = camera.world_to_screen(a.x, a.y), camera.world_to_screen(b.x, b.y)
            if link.id in bad_links:
                canvas.line(pa, pb, width + 8, (*theme.ERROR, 120))
            _paint_link(
                canvas,
                kind,
                (pa, pb),
                width=width,
                zoom=zoom,
                rest_px=camera.scale(design.link_length(link)),
            )

    for number, t in enumerate(design.thrusters, start=1):
        link = design.link(t.link)
        a, b = design.node(link.a), design.node(link.b)
        tag = paint_thruster(
            canvas,
            camera.world_to_screen(a.x, a.y),
            camera.world_to_screen(b.x, b.y),
            max(8.0, camera.scale(_THRUSTER_HALF_M)),
            toward_b=t.toward == link.b,
        )
        if font is not None and len(design.thrusters) > 1:
            paint_rocket_tag(canvas, font, tag, number)

    for g in design.gyros:
        link = design.link(g.link)
        a, b = design.node(link.a), design.node(link.b)
        paint_gyro(
            canvas,
            camera.world_to_screen(a.x + (b.x - a.x) * _GYRO_AT, a.y + (b.y - a.y) * _GYRO_AT),
            camera.scale(_GYRO_RADIUS_M),
            0.6,
        )

    for wheel in design.wheels:
        n = design.node(wheel.node)
        paint_hub(
            canvas,
            camera.world_to_screen(n.x, n.y),
            camera.scale(wheel_radius(wheel, catalog)),
            math.pi / 2,
            driven=wheel.kind is WheelKind.MOTOR,
        )

    for n in design.nodes:
        center = camera.world_to_screen(n.x, n.y)
        r_px = camera.scale(VehicleFactory(catalog).node_radius(n.is_core, n.ballast, n.batteries))
        if n.is_core:
            paint_core(canvas, center, r_px, 0.0)
        elif n.ballast or n.batteries:
            paint_load(canvas, center, r_px, (n.ballast, n.batteries))
        elif (hinge := design.hinge_at(n.id)) is not None:
            paint_hinge(
                canvas, center, camera.scale(_HINGE_RADIUS_M), clockwise=hinge.swing_deg < 0
            )
        elif design.wheel_on(n.id) is None:
            paint_node(canvas, center, r_px)
        highlight: theme.Color | None = None
        if n.id in bad_nodes:
            highlight = theme.ERROR
        elif n.id == selected_node:
            highlight = theme.ACCENT
        elif n.id == hover_node:
            highlight = theme.HIGHLIGHT
        if highlight is not None:
            ring_r = max(r_px, 5) + 5
            canvas.circle(center, ring_r + 2, (*highlight, 60))
            canvas.ring(center, ring_r, highlight)
            canvas.ring(center, ring_r + 1, highlight)
