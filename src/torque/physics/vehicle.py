"""Runtime vehicle: pymunk bodies and joints built from a design, plus battery, motors and breaking.

Created by :class:`torque.physics.factory.VehicleFactory`. Call :meth:`Vehicle.after_step`
once after every physics step.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import pymunk

from torque.domain.design import LinkKind, WheelKind


@dataclass(slots=True, eq=False)
class NodePart:
    node_id: int
    body: pymunk.Body
    shape: pymunk.Circle
    is_core: bool
    ballast: int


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


@dataclass(slots=True, eq=False)
class WheelPart:
    wheel_id: int
    node_id: int
    kind: WheelKind
    body: pymunk.Body
    shape: pymunk.Circle
    axle: pymunk.PivotJoint
    motor: pymunk.SimpleMotor | None = None
    max_torque: float = 0.0
    max_rate: float = 0.0
    break_force: float = float("inf")
    load: float = 0.0
    """Smoothed axle force, in newtons."""
    stress: float = 0.0
    """Smoothed axle load as a fraction of its break force."""
    detached: bool = False
    """True once the axle broke: the wheel is loose debris."""

    @property
    def is_driven(self) -> bool:
        return self.motor is not None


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
    ) -> None:
        self._space = space
        self.nodes = nodes
        self.links = links
        self.wheels = wheels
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
        self._rolling_torque_per_radius = (
            rolling_resistance * total_mass * abs(gravity) / len(wheels) if wheels else 0.0
        )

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

    @property
    def broken_count(self) -> int:
        """Number of joints that have failed so far (links and wheel axles)."""
        return len(self.broken_links) + len(self.detached_wheels)

    def core_has_drive(self) -> bool:
        """True while some working motor is still structurally connected to the core."""
        reachable = self._nodes_reachable_from(self.core.node_id)
        return any(w.is_driven and w.node_id in reachable for w in self.wheels.values())

    # ---- control -------------------------------------------------------------------------

    def set_throttle(self, throttle: float) -> None:
        self.throttle = max(-1.0, min(1.0, throttle))
        self._apply_motor_commands()

    def _apply_motor_commands(self) -> None:
        powered = self.has_energy and self.throttle != 0.0
        for w in self.wheels.values():
            if w.motor is None:
                continue
            w.motor.rate = self.throttle * w.max_rate
            w.motor.max_force = w.max_torque if powered else 0.0

    # ---- per-step update -----------------------------------------------------------------

    def before_step(self, dt: float) -> None:
        """Apply rolling resistance: a Coulomb braking torque that never reverses a wheel."""
        if self._rolling_torque_per_radius <= 0.0:
            return
        for w in self.wheels.values():
            body = w.body
            omega = body.angular_velocity
            if omega == 0.0:
                continue
            torque = self._rolling_torque_per_radius * w.shape.radius
            stop_torque = body.moment * abs(omega) / dt
            body.torque -= math.copysign(min(torque, stop_torque), omega)

    def after_step(self, dt: float) -> None:
        self._drain_battery(dt)
        self._check_breaks(dt)

    def _drain_battery(self, dt: float) -> None:
        if not self.has_energy:
            return
        used = 0.0
        for w in self.wheels.values():
            m = w.motor
            if m is None:
                continue
            torque = m.impulse / dt
            omega = w.body.angular_velocity - m.a.angular_velocity
            used += abs(torque * omega) * dt
        self.energy_j = max(0.0, self.energy_j - used)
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
            force = sum(j.impulse for j in link.extra) / dt
            force += max((j.impulse / dt for j in link.joints), default=0.0)
            link.load += (force - link.load) * k
            link.stress = link.load / link.break_force
            if link.load > link.break_force:
                newly_broken.append(link)
        for link in newly_broken:
            self._break(link)
        if newly_broken:
            self._rehome_motors()

        for wheel in self.wheels.values():
            if wheel.detached:
                continue
            wheel.load += (wheel.axle.impulse / dt - wheel.load) * k
            wheel.stress = wheel.load / wheel.break_force
            if wheel.load > wheel.break_force:
                self._detach(wheel)

    def _detach(self, wheel: WheelPart) -> None:
        """Break a wheel's axle: the wheel (and its motor, if any) leaves the vehicle."""
        wheel.detached = True
        wheel.stress = 0.0
        self._space.remove(wheel.axle)
        if wheel.motor is not None:
            self._space.remove(wheel.motor)
            wheel.motor = None
        self.detached_wheels.append(wheel.wheel_id)

    def _break(self, link: LinkPart) -> None:
        link.broken = True
        link.stress = 0.0
        self._space.remove(*link.joints, *link.extra)
        self.broken_links.append(link.link_id)

    def _rehome_motors(self) -> None:
        """Re-attach motors whose reaction beam broke to another intact beam, or remove them."""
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
                lk.kind is LinkKind.BEAM
                and not lk.broken
                and lk.body is not None
                and node_id in (lk.node_a, lk.node_b)
            ):
                return lk.body
        return None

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
