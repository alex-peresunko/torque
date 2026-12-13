"""Turns a validated :class:`VehicleDesign` into a runtime :class:`Vehicle` (ADR 0003)."""

from __future__ import annotations

import pymunk

from torque.domain.design import Link, LinkKind, Node, VehicleDesign, Wheel, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.physics.vehicle import LinkPart, NodePart, Vehicle, WheelPart
from torque.physics.world import VEHICLE_GROUP, CollisionType

_FILTER = pymunk.ShapeFilter(group=VEHICLE_GROUP)
_FRAME_FRICTION = 0.7


class VehicleFactory:
    def __init__(self, catalog: Catalog = DEFAULT_CATALOG) -> None:
        self.catalog = catalog

    def node_radius(self, is_core: bool, ballast: int) -> float:
        if is_core:
            return self.catalog.core.radius
        return self.catalog.node.radius + 0.03 * ballast

    def lowest_point(self, design: VehicleDesign) -> float:
        """Lowest y of any part in design space (wheels included)."""
        lows = [n.y - self.node_radius(n.is_core, n.ballast) for n in design.nodes]
        for w in design.wheels:
            radius = (
                self.catalog.motor_wheel.radius
                if w.kind is WheelKind.MOTOR
                else self.catalog.wheel.radius
            )
            lows.append(design.node(w.node).y - radius)
        return min(lows, default=0.0)

    def build(
        self,
        design: VehicleDesign,
        space: pymunk.Space,
        battery_capacity_j: float,
        *,
        spawn: tuple[float, float] = (0.0, 0.0),
        rolling_resistance: float = 0.0,
        gravity: float = 9.81,
    ) -> Vehicle:
        """Build the design so that its lowest point sits at ``spawn`` (x is the design origin)."""
        dx = spawn[0]
        dy = spawn[1] - self.lowest_point(design)
        spring_mass = self._spring_mass_per_node(design)

        nodes: dict[int, NodePart] = {}
        for n in design.nodes:
            nodes[n.id] = self._make_node(
                space, n, (n.x + dx, n.y + dy), spring_mass.get(n.id, 0.0)
            )

        links: dict[int, LinkPart] = {}
        for lk in design.links:
            a, b = nodes[lk.a].body, nodes[lk.b].body
            links[lk.id] = (
                self._make_beam(space, lk, a, b)
                if lk.kind is LinkKind.BEAM
                else self._make_spring(space, lk, a, b)
            )

        wheels: dict[int, WheelPart] = {}
        for w in design.wheels:
            ref = next(
                (
                    p.body
                    for p in links.values()
                    if p.body is not None and w.node in (p.node_a, p.node_b)
                ),
                None,
            )
            wheels[w.id] = self._make_wheel(space, w, nodes[w.node].body, ref)

        return Vehicle(
            space,
            nodes,
            links,
            wheels,
            battery_capacity_j,
            rolling_resistance=rolling_resistance,
            gravity=gravity,
            joint_response_s=self.catalog.joints.response_s,
        )

    # ---- parts ---------------------------------------------------------------------------

    def _spring_mass_per_node(self, design: VehicleDesign) -> dict[int, float]:
        out: dict[int, float] = {}
        half = self.catalog.spring.mass / 2
        for lk in design.links:
            if lk.kind is LinkKind.SPRING:
                out[lk.a] = out.get(lk.a, 0.0) + half
                out[lk.b] = out.get(lk.b, 0.0) + half
        return out

    def _make_node(
        self,
        space: pymunk.Space,
        node: Node,
        pos: tuple[float, float],
        extra_mass: float,
    ) -> NodePart:
        cat = self.catalog
        is_core, ballast = node.is_core, node.ballast
        base = cat.core.mass if is_core else cat.node.mass
        mass = base + ballast * cat.ballast.mass_per_unit + extra_mass
        radius = self.node_radius(is_core, ballast)
        body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, radius))
        body.position = pos
        shape = pymunk.Circle(body, radius)
        shape.filter = _FILTER
        shape.friction = _FRAME_FRICTION
        shape.collision_type = CollisionType.CORE if is_core else CollisionType.VEHICLE
        space.add(body, shape)
        return NodePart(node.id, body, shape, is_core, ballast)

    def _make_beam(
        self, space: pymunk.Space, link: Link, a: pymunk.Body, b: pymunk.Body
    ) -> LinkPart:
        spec = self.catalog.beam
        pa, pb = a.position, b.position
        length = (pb - pa).length
        half = length / 2
        mass = max(0.1, spec.mass_per_m * length)
        body = pymunk.Body(
            mass, pymunk.moment_for_segment(mass, (-half, 0), (half, 0), spec.thickness)
        )
        body.position = (pa + pb) / 2
        body.angle = (pb - pa).angle
        shape = pymunk.Segment(body, (-half, 0), (half, 0), spec.thickness)
        shape.filter = _FILTER
        shape.friction = _FRAME_FRICTION
        shape.collision_type = CollisionType.VEHICLE
        pivots: list[pymunk.Constraint] = [
            pymunk.PivotJoint(body, a, pa),
            pymunk.PivotJoint(body, b, pb),
        ]
        space.add(body, shape, *pivots)
        return LinkPart(
            link_id=link.id,
            kind=LinkKind.BEAM,
            node_a=link.a,
            node_b=link.b,
            break_force=self.catalog.joints.beam,
            joints=pivots,
            body=body,
            shape=shape,
            rest_length=length,
        )

    def _make_spring(
        self, space: pymunk.Space, link: Link, a: pymunk.Body, b: pymunk.Body
    ) -> LinkPart:
        spec = self.catalog.spring
        rest = (b.position - a.position).length
        spring = pymunk.DampedSpring(a, b, (0, 0), (0, 0), rest, spec.stiffness, spec.damping)
        limit = pymunk.SlideJoint(
            a, b, (0, 0), (0, 0), rest * (1 - spec.travel), rest * (1 + spec.travel)
        )
        space.add(spring, limit)
        return LinkPart(
            link_id=link.id,
            kind=LinkKind.SPRING,
            node_a=link.a,
            node_b=link.b,
            break_force=self.catalog.joints.spring,
            joints=[limit],
            extra=[spring],
            rest_length=rest,
        )

    def _make_wheel(
        self,
        space: pymunk.Space,
        wheel: Wheel,
        node_body: pymunk.Body,
        reaction_body: pymunk.Body | None,
    ) -> WheelPart:
        cat = self.catalog
        motorised = wheel.kind is WheelKind.MOTOR
        mass = cat.motor_wheel.mass if motorised else cat.wheel.mass
        radius = cat.motor_wheel.radius if motorised else cat.wheel.radius
        friction = cat.motor_wheel.friction if motorised else cat.wheel.friction
        body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, radius))
        body.position = node_body.position
        shape = pymunk.Circle(body, radius)
        shape.filter = _FILTER
        shape.friction = friction
        shape.collision_type = CollisionType.VEHICLE
        axle = pymunk.PivotJoint(body, node_body, node_body.position)
        space.add(body, shape, axle)
        part = WheelPart(
            wheel.id, wheel.node, wheel.kind, body, shape, axle, break_force=cat.joints.axle
        )
        if motorised and reaction_body is not None:
            motor = pymunk.SimpleMotor(reaction_body, body, 0.0)
            motor.max_force = 0.0
            space.add(motor)
            part.motor = motor
            part.max_torque = cat.motor_wheel.max_torque
            part.max_rate = cat.motor_wheel.max_rate
        return part
