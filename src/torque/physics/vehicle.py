"""Runtime vehicle: pymunk bodies and joints built from a design, plus battery, motors,
actuators (thrusters, pistons, hinges), gyros, balloons, air drag, wing aerodynamics,
water and breaking.

Created by :class:`torque.physics.factory.VehicleFactory`. Call :meth:`Vehicle.before_step`
before and :meth:`Vehicle.after_step` after every physics step.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import pymunk

from torque.domain.design import LinkKind, WheelKind
from torque.domain.parts import MotorWheelSpec, TyreSpec, WaterSpec, WingSpec
from torque.physics.debris import Debris
from torque.physics.joint_force import pivot_impulse
from torque.physics.terrain.pools import Pool, pool_at
from torque.physics.wind import DRAG_K, STILL_AIR, AirFlow

Point = tuple[float, float]


@dataclass(slots=True, eq=False)
class NodePart:
    node_id: int
    body: pymunk.Body
    shape: pymunk.Circle
    is_core: bool
    ballast: int
    batteries: int = 0
    mount: pymunk.GearJoint | None = None
    """Bolts the node to one of its rigid links, so it turns with the frame and scrapes along
    the ground instead of rolling like a little wheel. None: it hangs free (ropes, springs)."""


@dataclass(slots=True, eq=False)
class LinkPart:
    link_id: int
    kind: LinkKind
    node_a: int
    node_b: int
    break_force: float
    joints: list[pymunk.Constraint]
    """Constraints whose load is checked for breaking (beam pivots / spring slide joint)."""
    extra: list[pymunk.Constraint] = field(default_factory=list)
    """Constraints that are removed with the link but never checked (spring force element)."""
    body: pymunk.Body | None = None
    shape: pymunk.Segment | None = None
    rest_length: float = 0.0
    load: float = 0.0
    """Smoothed force through the link's joints, in newtons."""
    stress: float = 0.0
    """Smoothed load as a fraction of the break force (0 = idle, 1 = about to break)."""
    broken: bool = False
    yield_force: float = float("inf")
    """Force at which the link gives way instead of breaking (pistons); scales ``stress``."""
    buckle_force: float = float("inf")
    """Long beams: push along the beam at which it folds, below its break force."""
    push: float = 0.0
    """Long beams: smoothed force squeezing it end to end, in newtons (negative: pull)."""
    buckled: bool = False
    """It broke by folding under a push."""
    aero_k: float = 0.0
    """Wing coefficient times span (N·s²/m²); 0 for links that ignore the air."""
    top_speed: float = float("inf")
    """Wings: airspeed (m/s) above which the wing flutters and then snaps."""
    airspeed: float = 0.0
    """Wings: speed through the air in the last step (m/s)."""
    flutter: float = 0.0
    """Wings: how close fluttering has brought the wing to snapping (0..1)."""
    shake: float = 0.0
    """Wings: how hard it visibly shakes, from near its top speed (0..1)."""
    piston: PistonDrive | None = None
    cord: BungeeCord | None = None


@dataclass(slots=True, eq=False)
class BungeeCord:
    """A bungee's elastic element. Its damping only acts while the cord is stretched."""

    spring: pymunk.DampedSpring
    damping: float

    def update(self) -> None:
        a, b = self.spring.a.position, self.spring.b.position
        taut = (b - a).length > self.spring.rest_length
        self.spring.damping = self.damping if taut else 0.0


@dataclass(slots=True, eq=False)
class PistonDrive:
    """Animates a piston's pin-joint length between its build length and the extended one."""

    joint: pymunk.PinJoint
    retracted: float
    extended: float
    speed: float

    def target(self, on: bool) -> float:
        return self.extended if on else self.retracted


@dataclass(slots=True, eq=False)
class ThrusterPart:
    thruster_id: int
    link_id: int
    direction: float
    """+1 pushes along the link body's local +x (toward its node b), -1 the other way."""
    force: float
    burn_s: float
    """How long it burns once lit."""
    number: int = 1
    """Its place in the lighting order, from 1."""
    lit: bool = False
    """Lit at some point: it burns until ``burn_left`` runs out, and is never lit again."""
    burn_left: float = 0.0
    firing: bool = False
    """Pushing this step: lit, fuel left, and its link still whole."""

    @property
    def spent(self) -> bool:
        return self.lit and self.burn_left <= 0.0

    @property
    def burn_share(self) -> float:
        """Share of its fuel left (1 before it is lit)."""
        return 1.0 if not self.lit else max(0.0, self.burn_left / self.burn_s)


@dataclass(slots=True, eq=False)
class HingePart:
    hinge_id: int
    node_id: int
    link_a: int
    link_b: int
    motor: pymunk.SimpleMotor
    limit: pymunk.RotaryLimitJoint
    rest_angle: float
    """Relative angle (b minus a) the hinge was built at; it holds this when off."""
    swing: float
    """Relative angle change when on, in radians (signed)."""
    max_torque: float
    max_rate: float
    gain: float = 8.0
    """Proportional gain from angle error (rad) to commanded relative spin (rad/s)."""
    active: bool = True
    """False once either link broke: the hinge is gone."""

    def relative_angle(self) -> float:
        return self.motor.b.angle - self.motor.a.angle


@dataclass(slots=True, eq=False)
class BalloonPart:
    """A steady upward pull on a node, with air drag. It has no body or shape of its own."""

    balloon_id: int
    node_id: int
    lift: float
    drag_k: float
    reach: float = 1.2
    """Height of the balloon's centre over its node, on its string."""
    radius: float = 0.3


@dataclass(slots=True, eq=False)
class GyroPart:
    """Turns its link back toward the world angle it was built at, against the static body."""

    gyro_id: int
    link_id: int
    motor: pymunk.SimpleMotor
    target_angle: float
    max_torque: float
    gain: float
    max_rate: float
    active: bool = True
    """False once its link broke."""
    effort: float = 0.0
    """Torque used in the last step as a fraction of its maximum (for drawing)."""

    def error(self) -> float:
        """Signed angle from the target, wrapped to (-pi, pi]."""
        delta = self.motor.b.angle - self.target_angle
        return math.atan2(math.sin(delta), math.cos(delta))


@dataclass(slots=True, eq=False)
class WheelPart:
    wheel_id: int
    node_id: int
    kind: WheelKind
    body: pymunk.Body
    shape: pymunk.Circle
    axle: pymunk.SlideJoint
    """The rim: a hard stop once the tyre has used up its travel."""
    motor: pymunk.SimpleMotor | None = None
    max_torque: float = 0.0
    max_rate: float = 0.0
    spin_draw: float = 0.0
    """Share of full power (max torque times spin) the motor draws while it turns under
    throttle, whether the tyre grips or not."""
    push: float = 0.0
    """Which way the motor turned the wheel this step: +1 forward, -1 backward."""
    friction: float = 1.0
    """Grip of the tyre while it rolls; a slipping tyre has less."""
    ground_load: float = 0.0
    """How hard the wheel pressed on whatever it touched in the last step (N); 0 in the air."""
    slip: float = 0.0
    """Speed of the tyre's tread over what it touched in the last step (m/s)."""
    break_force: float = float("inf")
    tyre: pymunk.DampedSpring | None = None
    """Zero-length damped spring from the node to the wheel centre."""
    load: float = 0.0
    """Smoothed axle force, in newtons."""
    stress: float = 0.0
    """Smoothed axle load as a fraction of its break force."""
    detached: bool = False
    """True once the axle broke: the wheel is loose debris."""

    @property
    def is_driven(self) -> bool:
        return self.motor is not None


@dataclass(slots=True, eq=False)
class FloatPart:
    """A body the water acts on: a round part (``radius``) or a rigid link (``segment``)."""

    body: pymunk.Body
    displaced_kg: float
    """Water it pushes aside when fully under: its buoyancy is this weight."""
    size: float
    """Its size across the flow, for drag."""
    radius: float = 0.0
    segment: pymunk.Segment | None = None
    paddle_m: float = 0.0
    """For wheels: how far below the centre the water grips the spinning tyre."""


class Vehicle:
    def __init__(
        self,
        space: pymunk.Space,
        nodes: dict[int, NodePart],
        links: dict[int, LinkPart],
        wheels: dict[int, WheelPart],
        battery_capacity_j: float,
        *,
        rolling_resistance: float = 0.0,
        gravity: float = 9.81,
        joint_response_s: float = 0.0,
        tyre: TyreSpec | None = None,
        water: WaterSpec | None = None,
        wing: WingSpec | None = None,
        motor: MotorWheelSpec | None = None,
        thrusters: dict[int, ThrusterPart] | None = None,
        hinges: dict[int, HingePart] | None = None,
        balloons: dict[int, BalloonPart] | None = None,
        gyros: dict[int, GyroPart] | None = None,
    ) -> None:
        self._space = space
        self.nodes = nodes
        self.links = links
        self.wheels = wheels
        self.thrusters = thrusters or {}
        self.hinges = hinges or {}
        self.balloons = balloons or {}
        self.popped: list[tuple[int, tuple[float, float]]] = []
        """Balloons burst so far, with where they were (for effects)."""
        self.gyros = gyros or {}
        self.air: AirFlow = STILL_AIR
        """The wind around the vehicle this step (set by the session before each step)."""
        self._air_pieces: list[list[tuple[pymunk.Body, float]]] = []
        self._air_pieces_for = -1
        """Broken-joint count the air pieces were worked out for."""
        self.pools: list[Pool] = []
        """The water around the vehicle this step (set by the session before each step)."""
        self.water = water or WaterSpec()
        self.wing = wing or WingSpec()
        self.motor = motor or MotorWheelSpec()
        self.tyre = tyre or TyreSpec()
        self._rolling_resistance = rolling_resistance
        self._floats: list[FloatPart] | None = None
        self._gravity = abs(gravity)
        self.actuators_on = False
        """Pistons extended and hinges swung."""
        self.battery_capacity_j = battery_capacity_j
        self.energy_j = battery_capacity_j
        self.throttle = 0.0
        self.broken_links: list[int] = []
        self.detached_wheels: list[int] = []
        self.joint_response_s = joint_response_s
        cores = [n for n in nodes.values() if n.is_core]
        if len(cores) != 1:
            raise ValueError("a vehicle needs exactly one core")
        self.core = cores[0]
        total_mass = sum(b.mass for b in self._bodies())
        if tyre is not None and wheels:
            self._fit_tyres(tyre, total_mass / len(wheels), abs(gravity))
        self._debris = Debris()

    def _fit_tyres(self, tyre: TyreSpec, share: float, gravity: float) -> None:
        """Size every tyre for an even share of the vehicle: same sag and damping on all."""
        for w in self.wheels.values():
            if w.tyre is None:
                continue
            k = share * gravity / (tyre.sag * w.shape.radius)
            w.tyre.stiffness = k
            w.tyre.damping = 2.0 * tyre.damping_ratio * math.sqrt(k * share)

    def _bodies(self) -> list[pymunk.Body]:
        bodies = [n.body for n in self.nodes.values()]
        bodies += [lk.body for lk in self.links.values() if lk.body is not None]
        bodies += [w.body for w in self.wheels.values()]
        return bodies

    # ---- state ---------------------------------------------------------------------------

    @property
    def position(self) -> tuple[float, float]:
        p = self.core.body.position
        return (p.x, p.y)

    @property
    def velocity(self) -> tuple[float, float]:
        v = self.core.body.velocity
        return (v.x, v.y)

    @property
    def energy_fraction(self) -> float:
        if self.battery_capacity_j <= 0:
            return 0.0
        return self.energy_j / self.battery_capacity_j

    @property
    def has_energy(self) -> bool:
        return self.energy_j > 0.0

    def refuel(self, fraction: float) -> None:
        """Add ``fraction`` of the battery's capacity, up to full."""
        gained = max(0.0, fraction) * self.battery_capacity_j
        self.energy_j = min(self.battery_capacity_j, self.energy_j + gained)
        self._apply_motor_commands()

    def spend(self, energy_j: float) -> None:
        """Use ``energy_j`` joules, down to empty."""
        self.energy_j = max(0.0, self.energy_j - energy_j)
        self._apply_motor_commands()

    def drain(self, fraction: float) -> None:
        """Burn ``fraction`` of the battery's capacity (a lightning strike), down to empty."""
        self.energy_j = max(0.0, self.energy_j - fraction * self.battery_capacity_j)
        self._apply_motor_commands()

    def balloon_tops(self) -> dict[int, tuple[float, float]]:
        """Where each balloon floats: straight over its node, at the end of its string."""
        out: dict[int, tuple[float, float]] = {}
        for b in self.balloons.values():
            p = self.nodes[b.node_id].body.position
            out[b.balloon_id] = (p.x, p.y + b.reach)
        return out

    def pop_balloon(self, balloon_id: int) -> None:
        """Burst a balloon: its lift is gone for the rest of the run."""
        balloon = self.balloons.pop(balloon_id, None)
        if balloon is not None:
            p = self.nodes[balloon.node_id].body.position
            self.popped.append((balloon_id, (p.x, p.y + balloon.reach)))

    def round_parts(self) -> list[tuple[pymunk.Body, float]]:
        """Every node and wheel body with its collision radius, core first."""
        parts = [(self.core.body, self.core.shape.radius)]
        parts += [(n.body, n.shape.radius) for n in self.nodes.values() if not n.is_core]
        parts += [(w.body, w.shape.radius) for w in self.wheels.values()]
        return parts

    def part_positions(self) -> list[tuple[float, float]]:
        """Centres of every node and wheel, attached or not (fuel pickups)."""
        bodies = [n.body for n in self.nodes.values()] + [w.body for w in self.wheels.values()]
        return [(b.position.x, b.position.y) for b in bodies]

    @property
    def broken_count(self) -> int:
        """Number of joints that have failed so far (links and wheel axles)."""
        return len(self.broken_links) + len(self.detached_wheels)

    @property
    def has_wings(self) -> bool:
        """True while any wing is still on."""
        return any(lk.aero_k > 0.0 and not lk.broken for lk in self.links.values())

    @property
    def wing_shake(self) -> float:
        """How hard the shakiest wing flutters (0..1)."""
        return max(
            (lk.shake for lk in self.links.values() if lk.aero_k > 0.0 and not lk.broken),
            default=0.0,
        )

    @property
    def lift_share(self) -> float:
        """Share of the wings' lift the air still gives at the driver's height."""
        return self.air.lift_at(self.core.body.position.y)

    def rockets_ready(self) -> list[ThrusterPart]:
        """Rockets that can still be lit, in lighting order."""
        return sorted(
            (t for t in self.thrusters.values() if not t.lit and not self.links[t.link_id].broken),
            key=lambda t: t.number,
        )

    @property
    def rockets_burning(self) -> list[ThrusterPart]:
        return [t for t in self.thrusters.values() if t.firing]

    @property
    def has_actuators(self) -> bool:
        return bool(self.hinges) or any(lk.piston is not None for lk in self.links.values())

    def actuators_moving(self) -> bool:
        """True while some piston or hinge is still travelling toward its target."""
        if not self.has_energy:
            return False
        for link in self.links.values():
            drive = link.piston
            if drive is not None and not link.broken:
                target = drive.target(self.actuators_on)
                if abs(drive.joint.distance - target) > 0.01:
                    return True
        for h in self.hinges.values():
            target = h.rest_angle + (h.swing if self.actuators_on else 0.0)
            if h.active and abs(target - h.relative_angle()) > 0.05:
                return True
        return False

    def core_has_drive(self) -> bool:
        """True while some working motor is still structurally connected to the core."""
        reachable = self._nodes_reachable_from(self.core.node_id)
        return any(w.is_driven and w.node_id in reachable for w in self.wheels.values())

    # ---- control -------------------------------------------------------------------------

    def set_throttle(self, throttle: float) -> None:
        self.throttle = max(-1.0, min(1.0, throttle))
        self._apply_motor_commands()

    def ignite_next(self) -> ThrusterPart | None:
        """Light the next unused rocket; returns it, or None if none are left or the
        battery is flat (the igniter needs a spark)."""
        ready = self.rockets_ready()
        if not ready or not self.has_energy:
            return None
        rocket = ready[0]
        rocket.lit = True
        rocket.burn_left = rocket.burn_s
        return rocket

    def toggle_actuators(self) -> bool:
        """Extend every piston and swing every hinge, or bring them back. Returns the new state."""
        self.actuators_on = not self.actuators_on
        return self.actuators_on

    def _apply_motor_commands(self) -> None:
        """Set every motor's target speed and the torque it has at the speed it turns now."""
        powered = self.has_energy and self.throttle != 0.0
        way = math.copysign(1.0, self.throttle)
        for w in self.wheels.values():
            if w.motor is None:
                continue
            w.motor.rate = self.throttle * w.max_rate
            if not powered:
                w.motor.max_force = 0.0
                w.push = 0.0
                continue
            spin = way * _forward_spin(w) / w.max_rate
            target = abs(self.throttle)
            w.push = way if spin <= target else -way
            w.motor.max_force = w.max_torque * motor_share(spin, target, self.motor)

    # ---- per-step update -----------------------------------------------------------------

    def before_step(self, dt: float) -> None:
        """Apply per-step forces: tyre grip, rolling resistance, thrust, air, water, drives."""
        self._apply_motor_commands()
        self._feel_ground(dt)
        self._apply_rolling_resistance(dt)
        self._slacken_cords()
        self._apply_thrust()
        self._apply_aero(dt)
        self._apply_balloons(dt)
        self._apply_drag(dt)
        self._apply_water(dt)
        self._drive_gyros(dt)
        self._drive_pistons(dt)
        self._drive_hinges()

    def _apply_thrust(self) -> None:
        for t in self.thrusters.values():
            link = self.links[t.link_id]
            t.firing = t.burn_left > 0.0 and not link.broken and link.body is not None
            if t.firing and link.body is not None:
                link.body.apply_force_at_local_point((t.direction * t.force, 0.0), (0.0, 0.0))

    def _apply_aero(self, dt: float) -> None:
        """Air force on wings, clamped so it can't overshoot.

        The flat-plate force ``-k (v.n) |v| n`` is split into drag (against the airflow) and
        lift (across it). The lift fades past the stall angle, and skin drag
        ``skin * k |v|^2`` always acts against the airflow. High above the ground the air
        thins and the whole force fades with it, so wings neither lift nor slow a fall."""
        spec = self.wing
        for link in self.links.values():
            body = link.body
            if link.aero_k <= 0.0 or link.broken or body is None:
                continue
            y = body.position.y
            v = body.velocity - self.air.at(y)
            speed = v.length
            link.airspeed = speed
            if speed < 1e-6:
                continue
            u = v / speed
            n = pymunk.Vec2d(-math.sin(body.angle), math.cos(body.angle))
            vn = v.dot(n)
            plate = n * (-math.copysign(link.aero_k * abs(vn) * speed, vn))
            along = plate.dot(u)
            lift = plate - u * along
            attack = math.degrees(math.asin(min(1.0, abs(vn) / speed)))
            thin = self.air.lift_at(y)
            if thin <= 0.0:
                continue
            skin = spec.skin_drag * link.aero_k * speed * speed
            force = (lift * stall_share(attack, spec) + u * (along - skin)) * thin
            mass = body.mass + self._node_mass(link.node_a) + self._node_mass(link.node_b)
            limit = mass * speed / dt * 0.5
            if force.length > limit:
                force = force * (limit / force.length)
            body.apply_force_at_world_point(force, body.position)

    def _slacken_cords(self) -> None:
        for link in self.links.values():
            if link.cord is not None and not link.broken:
                link.cord.update()

    def _apply_balloons(self, dt: float) -> None:
        """Lift straight up, fading in thin air like a wing's (so a balloon floats up only
        until it just carries its load), plus drag clamped so it can't reverse the node."""
        for b in self.balloons.values():
            body = self.nodes[b.node_id].body
            v = body.velocity - self.air.at(body.position.y)
            speed = v.length
            fx, fy = 0.0, b.lift * self.air.lift_at(body.position.y)
            if speed > 0.0:
                drag = min(b.drag_k * speed * speed, body.mass * speed / dt * 0.5)
                fx -= v.x / speed * drag
                fy -= v.y / speed * drag
            body.apply_force_at_world_point((fx, fy), body.position)

    def _apply_drag(self, dt: float) -> None:
        """The air on the bare parts: ``DRAG_K * S * |U| * U`` on every piece that still holds
        together, with ``U`` the air's velocity past its centre of mass and ``S`` the size of
        all its bare parts. Wind and motion are one and the same to it, so nothing drifts
        faster than the wind that carries it.

        The force is shared out by mass, so it slows a piece without damping its spin or
        straining its joints, and is clamped so it can't overshoot. Wings and balloons feel
        the air through their own forces instead."""
        if self._air_pieces_for != self.broken_count:
            self._air_pieces = self._find_air_pieces()
            self._air_pieces_for = self.broken_count
        air = self.air
        for parts in self._air_pieces:
            if not parts:
                continue
            mass = total = ux = uy = wx = wy = 0.0
            for body, size in parts:
                m, v = body.mass, body.velocity
                w = air.at(body.position.y)
                mass += m
                total += size
                ux -= m * v.x
                uy -= m * v.y
                wx += size * w[0]
                wy += size * w[1]
            ux = ux / mass + wx / total
            uy = uy / mass + wy / total
            k = min(DRAG_K * total * math.hypot(ux, uy), mass / dt * 0.5) / mass
            for body, _ in parts:
                body.force += (k * body.mass * ux, k * body.mass * uy)

    def _find_air_pieces(self) -> list[list[tuple[pymunk.Body, float]]]:
        """Every loose or whole piece's bare bodies, with their size across the flow (m)."""
        sizes: dict[pymunk.Shape, float] = {
            n.shape: 2.0 * n.shape.radius for n in self.nodes.values()
        }
        sizes |= {w.shape: 2.0 * w.shape.radius for w in self.wheels.values()}
        sizes |= {
            lk.shape: lk.rest_length * 0.15
            for lk in self.links.values()
            if lk.shape is not None and (lk.broken or lk.aero_k <= 0.0)
        }
        return [
            [
                (s.body, sizes[s])
                for s in piece
                if s in sizes and s.body is not None and s.body.body_type == pymunk.Body.DYNAMIC
            ]
            for piece in self.pieces()
        ]

    def _apply_water(self, dt: float) -> None:
        """Buoyancy and drag on every part in water or mud, attached or not.

        Buoyancy is the weight of the displaced water (or the heavier mud), pushing up at the
        middle of the part's wet piece, so a floating frame rights itself. Drag uses the
        speed past the wet piece; a wheel's is taken low on its tyre, so spinning it paddles.
        Mud drags far harder, and even slow motion through it is resisted."""
        if not self.pools:
            return
        if self._floats is None:
            self._floats = self.float_parts()
        spec = self.water
        for part in self._floats:
            wet, centre, pool = self.wetness(part)
            if wet <= 0.0 or pool is None:
                continue
            body = part.body
            density = spec.mud_density if pool.mud else 1.0
            lift = part.displaced_kg * density * self._gravity * wet
            body.apply_force_at_world_point((0.0, lift), centre)
            paddle = part.paddle_m * (spec.mud_paddle / spec.paddle if pool.mud else 1.0)
            probe = (centre[0], centre[1] - paddle)
            v = body.velocity_at_world_point(probe)
            speed = v.length
            if speed == 0.0:
                continue
            k = spec.mud_drag_k if pool.mud else spec.drag_k
            c = spec.mud_viscous if pool.mud else 0.0
            arm = math.hypot(probe[0] - body.position.x, probe[1] - body.position.y)
            reach = 1.0 / body.mass + arm * arm / body.moment
            want = (k * speed + c) * part.size * wet * speed
            drag = min(want, 0.5 * speed / dt / reach)
            body.apply_force_at_world_point(v * (-drag / speed), probe)

    def in_water(self) -> bool:
        """True while any part of the vehicle is in water or mud."""
        if not self.pools:
            return False
        if self._floats is None:
            self._floats = self.float_parts()
        return any(self.wetness(p)[0] > 0.0 for p in self._floats)

    def wetness(self, part: FloatPart) -> tuple[float, Point, Pool | None]:
        """How much of ``part`` is under the surface (0-1), the middle of its wet piece, and
        the pool it is in."""
        body = part.body
        if part.segment is None:
            x, y = body.position
            pool = pool_at(self.pools, x)
            if pool is None:
                return 0.0, (x, y), None
            return _circle_under(pool.level - y, part.radius), (x, y), pool
        a = body.local_to_world(part.segment.a)
        b = body.local_to_world(part.segment.b)
        pool = pool_at(self.pools, (a.x + b.x) / 2)
        if pool is None:
            return 0.0, (a.x, a.y), None
        wet, centre = _segment_under((a.x, a.y), (b.x, b.y), pool.level)
        return wet, centre, pool

    def float_parts(self) -> list[FloatPart]:
        """Every body the water acts on, with how much water it displaces."""
        spec = self.water
        parts = [
            FloatPart(
                n.body,
                spec.core_kg if n.is_core else spec.node_kg,
                2.0 * n.shape.radius,
                radius=n.shape.radius,
            )
            for n in self.nodes.values()
        ]
        per_m = {
            LinkKind.BEAM: spec.beam_kg_per_m,
            LinkKind.WING: spec.wing_kg_per_m,
            LinkKind.SKID: spec.skid_kg_per_m,
        }
        for lk in self.links.values():
            if lk.body is not None and lk.shape is not None:
                kg = per_m.get(lk.kind, spec.beam_kg_per_m) * lk.rest_length
                parts.append(FloatPart(lk.body, kg, lk.rest_length, segment=lk.shape))
        for w in self.wheels.values():
            r = w.shape.radius
            parts.append(
                FloatPart(
                    w.body,
                    spec.wheel_share * w.body.mass,
                    2.0 * r,
                    radius=r,
                    paddle_m=spec.paddle * r,
                )
            )
        return parts

    def _drive_gyros(self, dt: float) -> None:
        powered = self.has_energy
        for g in self.gyros.values():
            if not g.active:
                continue
            spin = max(-g.max_rate, min(g.max_rate, -g.gain * g.error()))
            # pymunk's SimpleMotor drives b.w - a.w toward -rate; a is the static body
            g.motor.rate = -spin
            g.motor.max_force = g.max_torque if powered else 0.0

    def _node_mass(self, node_id: int) -> float:
        return self.nodes[node_id].body.mass

    def _drive_pistons(self, dt: float) -> None:
        if not self.has_energy:
            return  # pistons hold where they are
        for link in self.links.values():
            drive = link.piston
            if drive is None or link.broken:
                continue
            target = drive.target(self.actuators_on)
            current = drive.joint.distance
            step = drive.speed * dt
            drive.joint.distance = current + max(-step, min(step, target - current))

    def _drive_hinges(self) -> None:
        for h in self.hinges.values():
            if not h.active:
                continue
            target = h.rest_angle + (h.swing if self.actuators_on and self.has_energy else 0.0)
            if not self.has_energy:
                target = h.relative_angle()  # hold
            spin = max(-h.max_rate, min(h.max_rate, h.gain * (target - h.relative_angle())))
            # pymunk's SimpleMotor drives b.w - a.w toward -rate
            h.motor.rate = -spin

    def _feel_ground(self, dt: float) -> None:
        """Measure how hard every wheel pressed on the ground in the last step and how fast its
        tread slid over it, and set its grip: a spinning or sliding tyre holds less."""
        for w in self.wheels.values():
            load, sliding = 0.0, 0.0
            body, radius = w.body, w.shape.radius

            def feel(arbiter: pymunk.Arbiter, body: pymunk.Body = body, r: float = radius) -> None:
                nonlocal load, sliding
                n = arbiter.normal  # from the wheel into what it touches
                press = abs(arbiter.total_impulse.dot(n)) / dt
                a, b = arbiter.bodies
                other = b if a is body else a
                point = body.position + n * r
                v = body.velocity_at_world_point(point) - other.velocity_at_world_point(point)
                load += press
                sliding += press * abs(v.cross(n))

            body.each_arbiter(feel)
            w.ground_load = load
            w.slip = sliding / load if load > 0.0 else 0.0
            w.shape.friction = w.friction * grip_share(w.slip, self.tyre)

    def _apply_rolling_resistance(self, dt: float) -> None:
        """A braking torque on every wheel, in step with how hard it presses on the ground.
        It never reverses the wheel, and a wheel in the air feels none."""
        if self._rolling_resistance <= 0.0:
            return
        for w in self.wheels.values():
            body = w.body
            omega = body.angular_velocity
            if omega == 0.0 or w.ground_load == 0.0:
                continue
            torque = self._rolling_resistance * w.ground_load * w.shape.radius
            stop_torque = body.moment * abs(omega) / dt
            body.torque -= math.copysign(min(torque, stop_torque), omega)

    def after_step(self, dt: float) -> None:
        self._drain_battery(dt)
        self._burn_rockets(dt)
        self._check_breaks(dt)
        self._check_flutter(dt)
        self._debris.update(self)

    def _burn_rockets(self, dt: float) -> None:
        """A lit rocket burns its fuel, even with its link broken, until it is spent."""
        for t in self.thrusters.values():
            if t.burn_left > 0.0:
                t.burn_left = max(0.0, t.burn_left - dt)

    def _check_flutter(self, dt: float) -> None:
        """A wing faster through the air than its top speed flutters, and snaps if it keeps
        on too long. Near and over the limit it shows as stress."""
        snapped: list[LinkPart] = []
        rate = dt / self.wing.flutter_s
        for link in self.links.values():
            if link.aero_k <= 0.0 or link.broken:
                continue
            over = link.airspeed / link.top_speed
            if over > 1.0:
                link.flutter = min(1.0, link.flutter + rate)
            else:
                link.flutter = max(0.0, link.flutter - rate)
            warn = min(1.0, max(0.0, (over - FLUTTER_WARN) / (1.0 - FLUTTER_WARN)))
            link.shake = max(warn, link.flutter)
            link.stress = max(link.stress, 0.8 * warn, link.flutter)
            if link.flutter >= 1.0:
                snapped.append(link)
        for link in snapped:
            self._break(link)
        if snapped:
            self._rehome_motors()

    def _drain_battery(self, dt: float) -> None:
        if not self.has_energy:
            return
        used = 0.0
        for w in self.wheels.values():
            m = w.motor
            if m is None:
                continue
            omega = _forward_spin(w)
            work = m.impulse * w.push * omega
            # a motor that is turned by its wheel brakes it and charges the battery
            used += work if work > 0.0 else work * self.motor.regen
            # a spinning motor draws current even when the tyre slips or is in the air
            used += w.spin_draw * w.max_torque * abs(self.throttle * omega) * dt
        for h in self.hinges.values():
            if h.active:
                omega = h.motor.b.angular_velocity - h.motor.a.angular_velocity
                used += abs(h.motor.impulse * omega)
        for link in self.links.values():
            drive = link.piston
            if drive is not None and not link.broken:
                a = self.nodes[link.node_a].body
                b = self.nodes[link.node_b].body
                axis = (b.position - a.position).normalized()
                rate = (b.velocity - a.velocity).dot(axis)
                used += abs(drive.joint.impulse * rate)
        for g in self.gyros.values():
            if g.active:
                torque = g.motor.impulse / dt
                g.effort = min(1.0, abs(torque) / g.max_torque) if g.max_torque else 0.0
                used += abs(g.motor.impulse * g.motor.b.angular_velocity)
        self.energy_j = min(self.battery_capacity_j, max(0.0, self.energy_j - used))
        if not self.has_energy:
            self._apply_motor_commands()

    def _smoothing(self, dt: float) -> float:
        if self.joint_response_s <= 0.0:
            return 1.0
        return min(1.0, dt / self.joint_response_s)

    def _check_breaks(self, dt: float) -> None:
        k = self._smoothing(dt)
        newly_broken: list[LinkPart] = []
        for link in self.links.values():
            if link.broken:
                continue
            force = sum(abs(j.impulse) for j in link.extra) / dt
            force += max((j.impulse / dt for j in link.joints), default=0.0)
            link.load += (force - link.load) * k
            link.stress = link.load / min(link.break_force, link.yield_force)
            if link.buckle_force < link.break_force:
                link.push += (squeeze(link) / dt - link.push) * k
                link.stress = max(link.stress, link.push / link.buckle_force)
                link.buckled = link.push > link.buckle_force
            if link.load > link.break_force or link.buckled:
                newly_broken.append(link)
        for link in newly_broken:
            self._break(link)
        if newly_broken:
            self._rehome_motors()

        for wheel in self.wheels.values():
            if wheel.detached:
                continue
            tyre = abs(wheel.tyre.impulse) if wheel.tyre is not None else 0.0
            force = (tyre + wheel.axle.impulse) / dt
            wheel.load += (force - wheel.load) * k
            wheel.stress = wheel.load / wheel.break_force
            if wheel.load > wheel.break_force:
                self._detach(wheel)

    def _detach(self, wheel: WheelPart) -> None:
        """Break a wheel's axle: the wheel (and its motor, if any) leaves the vehicle."""
        wheel.detached = True
        wheel.stress = 0.0
        self._space.remove(wheel.axle)
        if wheel.tyre is not None:
            self._space.remove(wheel.tyre)
        if wheel.motor is not None:
            self._space.remove(wheel.motor)
            wheel.motor = None
        self.detached_wheels.append(wheel.wheel_id)

    def _break(self, link: LinkPart) -> None:
        link.broken = True
        link.stress = 0.0
        link.shake = 0.0
        self._space.remove(*link.joints, *link.extra)
        self.broken_links.append(link.link_id)
        for h in self.hinges.values():
            if h.active and link.link_id in (h.link_a, h.link_b):
                h.active = False
                self._space.remove(h.motor, h.limit)
        for g in self.gyros.values():
            if g.active and g.link_id == link.link_id:
                g.active = False
                g.effort = 0.0
                self._space.remove(g.motor)

    def _rehome_motors(self) -> None:
        """Re-attach motors and nodes whose beam broke to another intact beam, or free them."""
        for n in self.nodes.values():
            if n.mount is not None and not self._beam_attached(n.mount.a, n.node_id):
                self._space.remove(n.mount)
                n.mount = mount_node(self._space, n.body, self._find_reaction_body(n.node_id))
        for w in self.wheels.values():
            m = w.motor
            if m is None or self._beam_attached(m.a, w.node_id):
                continue
            self._space.remove(m)
            ref = self._find_reaction_body(w.node_id)
            if ref is None:
                w.motor = None
                continue
            new = pymunk.SimpleMotor(ref, w.body, m.rate)
            new.max_force = m.max_force
            self._space.add(new)
            w.motor = new

    def _beam_attached(self, body: pymunk.Body, node_id: int) -> bool:
        return any(
            lk.body is body and not lk.broken and node_id in (lk.node_a, lk.node_b)
            for lk in self.links.values()
        )

    def _find_reaction_body(self, node_id: int) -> pymunk.Body | None:
        for lk in self.links.values():
            if (
                lk.kind.is_rigid
                and not lk.broken
                and lk.body is not None
                and node_id in (lk.node_a, lk.node_b)
            ):
                return lk.body
        return None

    def pieces(self) -> list[list[pymunk.Shape]]:
        """The shapes of every part still held together, the core's piece first."""
        out: list[list[pymunk.Shape]] = []
        placed: set[int] = set()
        for start in (self.core.node_id, *self.nodes):
            if start in placed:
                continue
            nodes = self._nodes_reachable_from(start)
            placed |= nodes
            piece: list[pymunk.Shape] = [self.nodes[n].shape for n in sorted(nodes)]
            for lk in self.links.values():
                if lk.shape is not None and not lk.broken and lk.node_a in nodes:
                    piece.append(lk.shape)
            piece += [
                w.shape for w in self.wheels.values() if not w.detached and w.node_id in nodes
            ]
            out.append(piece)
        out += [[lk.shape] for lk in self.links.values() if lk.shape is not None and lk.broken]
        out += [[w.shape] for w in self.wheels.values() if w.detached]
        return out

    def _nodes_reachable_from(self, start: int) -> set[int]:
        adjacency: dict[int, list[int]] = {n: [] for n in self.nodes}
        for lk in self.links.values():
            if not lk.broken:
                adjacency[lk.node_a].append(lk.node_b)
                adjacency[lk.node_b].append(lk.node_a)
        seen = {start}
        queue = deque([start])
        while queue:
            for nxt in adjacency[queue.popleft()]:
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        return seen


def mount_node(
    space: pymunk.Space, node: pymunk.Body, link: pymunk.Body | None
) -> pymunk.GearJoint | None:
    """Make ``node`` turn with ``link``; without one it stays free to spin."""
    if link is None:
        return None
    mount = pymunk.GearJoint(link, node, node.angle - link.angle, 1.0)
    space.add(mount)
    return mount


def squeeze(link: LinkPart) -> float:
    """Impulse (N·s) that pushed a rigid link's ends together in the last step; negative when
    it pulled them apart."""
    body = link.body
    near, far = link.joints
    if body is None or not isinstance(near, pymunk.PivotJoint):
        return 0.0
    assert isinstance(far, pymunk.PivotJoint)
    along = pymunk.Vec2d(math.cos(body.angle), math.sin(body.angle))
    # each joint's first body is the link: a squeezed one pushes both of its nodes outward
    return (pivot_impulse(far) - pivot_impulse(near)).dot(along) / 2.0


def _forward_spin(wheel: WheelPart) -> float:
    """How fast a motor turns its wheel against the frame, positive toward +x (rad/s)."""
    assert wheel.motor is not None
    return wheel.motor.a.angular_velocity - wheel.body.angular_velocity


def motor_share(spin: float, target: float, spec: MotorWheelSpec) -> float:
    """Share of its full torque a motor has at ``spin`` when told to turn at ``target``
    (both as shares of its top spin rate, ``spin`` positive in the direction it is told).

    Full torque up to ``spec.knee``, then fading to none at the top rate. Past the target it
    brakes, harder the further past, up to ``spec.brake``."""
    if spin > target:
        return spec.brake * min(1.0, (spin - target) / BRAKE_SPAN)
    return min(1.0, max(0.0, (1.0 - spin) / (1.0 - spec.knee)))


def grip_share(slip: float, spec: TyreSpec) -> float:
    """Share of its rolling grip a tyre has left while its tread slides at ``slip`` m/s."""
    past = (slip - spec.slip_from) / (spec.slip_full - spec.slip_from)
    return 1.0 - (1.0 - spec.slip_grip) * min(1.0, max(0.0, past))


BRAKE_SPAN = 0.5
"""A motor brakes its hardest once it turns this share of its top rate past its target."""
FLUTTER_WARN = 0.85
"""A wing starts to show stress from this share of its top speed."""


def stall_share(attack_deg: float, spec: WingSpec) -> float:
    """Share of a wing's lift left at an angle of attack: all of it below the stall angle,
    then falling to ``spec.stall_lift``."""
    past = (attack_deg - spec.stall_deg) / spec.stall_span_deg
    return 1.0 - (1.0 - spec.stall_lift) * min(1.0, max(0.0, past))


def _circle_under(depth: float, radius: float) -> float:
    """Share of a circle's area under a water line ``depth`` above its centre."""
    if depth <= -radius:
        return 0.0
    if depth >= radius:
        return 1.0
    h = -depth  # distance from the centre down to the line
    area = radius * radius * math.acos(h / radius) - h * math.sqrt(radius * radius - h * h)
    return area / (math.pi * radius * radius)


def _segment_under(a: Point, b: Point, level: float) -> tuple[float, Point]:
    """Share of segment a-b under ``level``, and the middle of that wet piece."""
    a_wet, b_wet = a[1] < level, b[1] < level
    if a_wet and b_wet:
        return 1.0, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if not a_wet and not b_wet:
        return 0.0, a
    t = (level - a[1]) / (b[1] - a[1])
    cross = (a[0] + (b[0] - a[0]) * t, level)
    end = a if a_wet else b
    share = t if a_wet else 1.0 - t
    return share, ((end[0] + cross[0]) / 2, (end[1] + cross[1]) / 2)
