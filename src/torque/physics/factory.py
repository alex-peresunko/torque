"""Turns a validated :class:`VehicleDesign` into a runtime :class:`Vehicle` (ADR 0003)."""

from __future__ import annotations

import math

import pymunk

from torque.domain.design import (
    Gyro,
    Hinge,
    Link,
    LinkKind,
    Node,
    Thruster,
    VehicleDesign,
    Wheel,
    WheelKind,
    wheel_mass,
    wheel_radius,
)
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.physics.vehicle import (
    BalloonPart,
    BungeeCord,
    GyroPart,
    HingePart,
    LinkPart,
    NodePart,
    PistonDrive,
    ThrusterPart,
    Vehicle,
    WheelPart,
    mount_node,
)
from torque.physics.world import VEHICLE_GROUP, CollisionType

_FILTER = pymunk.ShapeFilter(group=VEHICLE_GROUP)
_FRAME_FRICTION = 0.7


class VehicleFactory:
    def __init__(self, catalog: Catalog = DEFAULT_CATALOG) -> None:
        self.catalog = catalog

    def node_radius(self, is_core: bool, ballast: int, batteries: int = 0) -> float:
        if is_core:
            return self.catalog.core.radius
        if batteries:
            return self.catalog.battery_pack.radius_for(batteries)
        return self.catalog.node.radius + 0.03 * ballast

    def lowest_point(self, design: VehicleDesign) -> float:
        """Lowest y of any part in design space (wheels included)."""
        lows = [n.y - self.node_radius(n.is_core, n.ballast, n.batteries) for n in design.nodes]
        for w in design.wheels:
            lows.append(design.node(w.node).y - wheel_radius(w, self.catalog))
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
        node_extra = self._bodyless_mass_per_node(design)
        link_extra = self._mass_mounted_on_links(design)

        nodes: dict[int, NodePart] = {}
        for n in design.nodes:
            nodes[n.id] = self._make_node(space, n, (n.x + dx, n.y + dy), node_extra.get(n.id, 0.0))

        links: dict[int, LinkPart] = {}
        for lk in design.links:
            a, b = nodes[lk.a].body, nodes[lk.b].body
            links[lk.id] = self._make_link(space, lk, a, b, link_extra.get(lk.id, 0.0))

        for n in design.nodes:
            rigid = next(
                (
                    p.body
                    for p in links.values()
                    if p.body is not None and n.id in (p.node_a, p.node_b)
                ),
                None,
            )
            nodes[n.id].mount = mount_node(space, nodes[n.id].body, rigid)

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

        thrusters = {
            t.id: self._make_thruster(t, links[t.link], number)
            for number, t in enumerate(design.thrusters, start=1)
        }
        hinges = {h.id: self._make_hinge(space, h, links) for h in design.hinges}
        balloon = self.catalog.balloon
        balloons = {
            b.id: BalloonPart(
                b.id,
                b.node,
                balloon.lift,
                balloon.drag_k,
                balloon.string_m + balloon.radius_m,
                balloon.radius_m,
            )
            for b in design.balloons
        }
        gyros = {g.id: self._make_gyro(space, g, links[g.link]) for g in design.gyros}

        return Vehicle(
            space,
            nodes,
            links,
            wheels,
            design.battery_capacity(battery_capacity_j, self.catalog),
            rolling_resistance=rolling_resistance,
            gravity=gravity,
            joint_response_s=self.catalog.joints.response_s,
            tyre=self.catalog.tyre,
            water=self.catalog.water,
            wing=self.catalog.wing,
            motor=self.catalog.motor_wheel,
            thrusters=thrusters,
            hinges=hinges,
            balloons=balloons,
            gyros=gyros,
        )

    # ---- parts ---------------------------------------------------------------------------

    def _bodyless_mass_per_node(self, design: VehicleDesign) -> dict[int, float]:
        """Links without a body of their own (springs, ropes, pistons, bungees), hinges and
        balloons weigh on their nodes."""
        out: dict[int, float] = {}
        for lk in design.links:
            if lk.kind.is_rigid:
                continue
            half = lk.kind.spec(self.catalog).mass_for(design.link_length(lk)) / 2
            out[lk.a] = out.get(lk.a, 0.0) + half
            out[lk.b] = out.get(lk.b, 0.0) + half
        for h in design.hinges:
            out[h.node] = out.get(h.node, 0.0) + self.catalog.hinge.mass
        for b in design.balloons:
            out[b.node] = out.get(b.node, 0.0) + self.catalog.balloon.mass
        return out

    def _mass_mounted_on_links(self, design: VehicleDesign) -> dict[int, float]:
        out: dict[int, float] = {}
        for t in design.thrusters:
            out[t.link] = out.get(t.link, 0.0) + self.catalog.thruster.mass
        for g in design.gyros:
            out[g.link] = out.get(g.link, 0.0) + self.catalog.gyro.mass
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
        packs = node.batteries
        mass = base + ballast * cat.ballast.mass_per_unit + extra_mass
        mass += packs * cat.battery_pack.mass_per_unit
        radius = self.node_radius(is_core, ballast, packs)
        body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, radius))
        body.position = pos
        shape = pymunk.Circle(body, radius)
        shape.filter = _FILTER
        shape.friction = _FRAME_FRICTION
        shape.collision_type = CollisionType.CORE if is_core else CollisionType.VEHICLE
        space.add(body, shape)
        return NodePart(node.id, body, shape, is_core, ballast, packs)

    def _make_link(
        self,
        space: pymunk.Space,
        link: Link,
        a: pymunk.Body,
        b: pymunk.Body,
        extra_mass: float,
    ) -> LinkPart:
        cat = self.catalog
        match link.kind:
            case LinkKind.BEAM:
                spec = cat.beam
                beam = self._make_rigid(
                    space,
                    link,
                    (a, b),
                    thickness=spec.thickness,
                    friction=spec.friction,
                    break_force=cat.joints.beam,
                    extra_mass=extra_mass,
                )
                if beam.rest_length > cat.joints.buckle_from_m:
                    beam.buckle_force = cat.joints.buckling(beam.rest_length)
                return beam
            case LinkKind.WING:
                wing = cat.wing
                part = self._make_rigid(
                    space,
                    link,
                    (a, b),
                    thickness=wing.thickness,
                    friction=wing.friction,
                    break_force=cat.joints.beam,
                    extra_mass=extra_mass,
                )
                part.aero_k = wing.lift_k * part.rest_length
                part.top_speed = wing.top_speed_for(part.rest_length)
                return part
            case LinkKind.SKID:
                skid = cat.skid
                return self._make_rigid(
                    space,
                    link,
                    (a, b),
                    thickness=skid.thickness,
                    friction=skid.friction,
                    break_force=cat.joints.skid,
                    extra_mass=extra_mass,
                )
            case LinkKind.SPRING:
                return self._make_spring(space, link, a, b)
            case LinkKind.ROPE:
                return self._make_rope(space, link, a, b)
            case LinkKind.PISTON:
                return self._make_piston(space, link, a, b)
            case LinkKind.BUNGEE:
                return self._make_bungee(space, link, a, b)

    def _make_rigid(
        self,
        space: pymunk.Space,
        link: Link,
        ends: tuple[pymunk.Body, pymunk.Body],
        *,
        thickness: float,
        friction: float,
        break_force: float,
        extra_mass: float,
    ) -> LinkPart:
        """A link with a body of its own, pinned to both nodes (beam, wing, skid)."""
        a, b = ends
        pa, pb = a.position, b.position
        length = (pb - pa).length
        half = length / 2
        mass = max(0.1, link.kind.spec(self.catalog).mass_for(length)) + extra_mass
        body = pymunk.Body(mass, pymunk.moment_for_segment(mass, (-half, 0), (half, 0), thickness))
        body.position = (pa + pb) / 2
        body.angle = (pb - pa).angle
        shape = pymunk.Segment(body, (-half, 0), (half, 0), thickness)
        shape.filter = _FILTER
        shape.friction = friction
        shape.collision_type = CollisionType.VEHICLE
        pivots: list[pymunk.Constraint] = [
            pymunk.PivotJoint(body, a, pa),
            pymunk.PivotJoint(body, b, pb),
        ]
        space.add(body, shape, *pivots)
        return LinkPart(
            link_id=link.id,
            kind=link.kind,
            node_a=link.a,
            node_b=link.b,
            break_force=break_force,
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

    def _make_rope(
        self, space: pymunk.Space, link: Link, a: pymunk.Body, b: pymunk.Body
    ) -> LinkPart:
        """Taut at its build length, slack when the ends come closer."""
        rest = (b.position - a.position).length
        rope = pymunk.SlideJoint(a, b, (0, 0), (0, 0), 0.0, rest)
        space.add(rope)
        return LinkPart(
            link_id=link.id,
            kind=LinkKind.ROPE,
            node_a=link.a,
            node_b=link.b,
            break_force=self.catalog.joints.rope,
            joints=[rope],
            rest_length=rest,
        )

    def _make_bungee(
        self, space: pymunk.Space, link: Link, a: pymunk.Body, b: pymunk.Body
    ) -> LinkPart:
        """Slack below its build length; above it a spring pulls back, up to a hard limit."""
        spec = self.catalog.bungee
        rest = (b.position - a.position).length
        stiffness = spec.stiffness_for(rest)

        def pull(_spring: pymunk.DampedSpring, dist: float) -> float:
            # pymunk's convention: positive force pushes the ends apart
            return -stiffness * (dist - rest) if dist > rest else 0.0

        cord = pymunk.DampedSpring(a, b, (0, 0), (0, 0), rest, stiffness, spec.damping)
        cord.force_func = pull
        limit = pymunk.SlideJoint(a, b, (0, 0), (0, 0), 0.0, rest * (1 + spec.stretch))
        space.add(cord, limit)
        return LinkPart(
            link_id=link.id,
            kind=LinkKind.BUNGEE,
            node_a=link.a,
            node_b=link.b,
            break_force=self.catalog.joints.bungee,
            joints=[limit],
            extra=[cord],
            rest_length=rest,
            cord=BungeeCord(cord, spec.damping),
        )

    def _make_piston(
        self, space: pymunk.Space, link: Link, a: pymunk.Body, b: pymunk.Body
    ) -> LinkPart:
        """A rigid strut whose length is driven; it yields (slips) above its max force."""
        spec = self.catalog.piston
        rest = (b.position - a.position).length
        pin = pymunk.PinJoint(a, b, (0, 0), (0, 0))
        pin.max_force = spec.max_force
        space.add(pin)
        return LinkPart(
            link_id=link.id,
            kind=LinkKind.PISTON,
            node_a=link.a,
            node_b=link.b,
            break_force=float("inf"),
            joints=[pin],
            rest_length=rest,
            yield_force=spec.max_force,
            piston=PistonDrive(pin, rest, rest * (1 + spec.extension), spec.speed),
        )

    def _make_thruster(self, thruster: Thruster, link: LinkPart, number: int) -> ThrusterPart:
        spec = self.catalog.thruster
        return ThrusterPart(
            thruster.id,
            thruster.link,
            1.0 if thruster.toward == link.node_b else -1.0,
            spec.force,
            spec.burn_s,
            number=number,
        )

    def _make_hinge(
        self, space: pymunk.Space, hinge: Hinge, links: dict[int, LinkPart]
    ) -> HingePart:
        spec = self.catalog.hinge
        a, b = links[hinge.link_a].body, links[hinge.link_b].body
        assert a is not None and b is not None, "hinges join rigid links"
        rest = b.angle - a.angle
        swing = math.radians(hinge.swing_deg)
        slack = math.radians(5.0)
        lo, hi = sorted((rest, rest + swing))
        motor = pymunk.SimpleMotor(a, b, 0.0)
        motor.max_force = spec.max_torque
        limit = pymunk.RotaryLimitJoint(a, b, lo - slack, hi + slack)
        space.add(motor, limit)
        return HingePart(
            hinge.id,
            hinge.node,
            hinge.link_a,
            hinge.link_b,
            motor,
            limit,
            rest,
            swing,
            spec.max_torque,
            spec.rate,
        )

    def _make_gyro(self, space: pymunk.Space, gyro: Gyro, link: LinkPart) -> GyroPart:
        spec = self.catalog.gyro
        assert link.body is not None, "gyros sit on rigid links"
        motor = pymunk.SimpleMotor(space.static_body, link.body, 0.0)
        motor.max_force = spec.max_torque
        space.add(motor)
        return GyroPart(
            gyro.id,
            gyro.link,
            motor,
            link.body.angle,
            spec.max_torque,
            spec.gain,
            spec.max_rate,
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
        mass = wheel_mass(wheel, cat)
        radius = wheel_radius(wheel, cat)
        friction = cat.motor_wheel.friction if motorised else cat.wheel.friction
        body = pymunk.Body(mass, pymunk.moment_for_circle(mass, 0, radius))
        body.position = node_body.position
        shape = pymunk.Circle(body, radius)
        shape.filter = _FILTER
        shape.friction = friction
        shape.collision_type = CollisionType.VEHICLE
        # The tyre is a damped spring the vehicle sizes to its weight (Vehicle._fit_tyres);
        # the rim is a hard stop once the tyre has used up its travel.
        tyre = pymunk.DampedSpring(node_body, body, (0, 0), (0, 0), 0.0, 0.0, 0.0)
        axle = pymunk.SlideJoint(body, node_body, (0, 0), (0, 0), 0.0, cat.tyre.travel * radius)
        space.add(body, shape, tyre, axle)
        part = WheelPart(
            wheel.id,
            wheel.node,
            wheel.kind,
            body,
            shape,
            axle,
            break_force=cat.joints.axle,
            tyre=tyre,
            friction=friction,
        )
        if motorised and reaction_body is not None:
            motor = pymunk.SimpleMotor(reaction_body, body, 0.0)
            motor.max_force = 0.0
            space.add(motor)
            part.motor = motor
            part.max_torque = cat.motor_wheel.max_torque
            part.max_rate = cat.motor_wheel.max_rate
            # a bigger wheel carries a bigger, thirstier motor (same push, more draw)
            part.spin_draw = cat.motor_wheel.spin_draw * cat.wheel_sizes[wheel.size].mass_scale
        return part
