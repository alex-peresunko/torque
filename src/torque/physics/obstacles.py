"""Moving obstacles at runtime: the bodies of the seesaws, bridges, wrecking balls and crushers
near the vehicle, built as it comes close and removed once it is past.

Wrecking balls and crushers are kinematic: their motion is a pure function of time
(:mod:`torque.physics.terrain.gauntlet`), so they move the same in every run of a seed. Seesaws
and bridge planks are ordinary physics, which pymunk keeps deterministic too.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import pymunk

from torque.physics.terrain import TerrainGenerator
from torque.physics.terrain.gauntlet import Obstacle, ObstacleKind, lift, swing
from torque.physics.world import CollisionType

_AHEAD_M = 90.0
_BEHIND_M = 50.0
BALL_RADIUS_M = 0.75
BALL_OVER_GROUND_M = 1.1
"""Height of the ball's centre over the ground at the bottom of its swing."""
SHAFT_M = 160.0
"""A crusher's shaft reaches this far up: there is no way over it."""
BLOCK_M = 2.4
"""Height of a crusher's block, under its shaft."""
PLANK_M = 1.0
PLANK_GAP_M = 0.05
PLANK_THICK_M = 0.12
_PLANK_KG = 18.0
_SEESAW_KG_PER_M = 22.0
_SEESAW_THICK_M = 0.1
_FRICTION = 0.9


@dataclass(eq=False)
class Plank:
    body: pymunk.Body
    shape: pymunk.Segment
    touched_at: float | None = None
    falling: bool = False


@dataclass(eq=False)
class Live:
    """One obstacle's bodies in the space."""

    plan: Obstacle
    ground: float
    """Ground height at its centre (bridges: at their left edge)."""
    bodies: list[pymunk.Body] = field(default_factory=list)
    shapes: list[pymunk.Shape] = field(default_factory=list)
    joints: list[pymunk.Constraint] = field(default_factory=list)
    planks: list[Plank] = field(default_factory=list)
    """A bridge's planks, left to right."""
    pivot: tuple[float, float] = (0.0, 0.0)
    """A seesaw's pivot or a wrecking ball's anchor."""
    level: float = 0.0
    """A crusher's lowest point (the ground under its block)."""


@dataclass(frozen=True, slots=True)
class Clatter:
    """Something an obstacle did that is worth a sound: a crusher landing, a plank dropping."""

    kind: ObstacleKind
    x: float


class Obstacles:
    """The obstacles of one run near the vehicle."""

    def __init__(self, generator: TerrainGenerator, space: pymunk.Space) -> None:
        self.generator = generator
        self._space = space
        self.live: dict[tuple[int, int], Live] = {}
        """Built obstacles by (zone index, obstacle index), in track order."""

    def update(self, x: float, t: float) -> None:
        """Build the obstacles coming into reach of ``x`` and remove the ones left behind."""
        gen = self.generator
        x0, x1 = x - _BEHIND_M, x + _AHEAD_M
        wanted: set[tuple[int, int]] = set()
        if x1 > gen.config.start_pad_m:
            for zone in gen.plan.zones_between(max(0.0, x0), x1):
                for i, plan in enumerate(zone.obstacles):
                    if plan.end >= x0 and plan.start <= x1:
                        wanted.add((zone.index, i))
                        if (zone.index, i) not in self.live:
                            self.live[(zone.index, i)] = self._build(plan, t)
        for key in [k for k in self.live if k not in wanted]:
            self._remove(self.live.pop(key))

    def step(self, t: float, dt: float) -> list[Clatter]:
        """Drive the kinematic obstacles for the step from ``t`` and drop touched planks."""
        out: list[Clatter] = []
        for live in self.live.values():
            plan = live.plan
            if plan.kind is ObstacleKind.PENDULUM:
                self._swing(live, t)
            elif plan.kind is ObstacleKind.CRUSHER:
                before, _ = lift(plan, t)
                self._crush(live, t)
                after, _ = lift(plan, t + dt)
                if before > 0.0 and after <= 0.0:
                    out.append(Clatter(plan.kind, plan.x))
            elif plan.kind is ObstacleKind.BRIDGE:
                out += self._crumble(live, t)
        return out

    # ---- building ------------------------------------------------------------------------

    def _build(self, plan: Obstacle, t: float) -> Live:
        match plan.kind:
            case ObstacleKind.SEESAW:
                live = self._build_seesaw(plan)
            case ObstacleKind.BRIDGE:
                live = self._build_bridge(plan)
            case ObstacleKind.PENDULUM:
                live = self._build_pendulum(plan)
            case ObstacleKind.CRUSHER:
                live = self._build_crusher(plan)
        for shape in live.shapes:
            shape.friction = _FRICTION
            shape.collision_type = CollisionType.OBSTACLE
        self._space.add(*live.bodies, *live.shapes, *live.joints)
        if plan.kind is ObstacleKind.PENDULUM:
            self._swing(live, t)
        elif plan.kind is ObstacleKind.CRUSHER:
            self._crush(live, t)
        return live

    def _build_seesaw(self, plan: Obstacle) -> Live:
        gen = self.generator
        half = plan.size / 2
        ground = gen.height(plan.x)
        pivot = (plan.x, ground + half * math.sin(plan.amount) + _SEESAW_THICK_M)
        mass = _SEESAW_KG_PER_M * plan.size
        a, b = (-half, 0.0), (half, 0.0)
        body = pymunk.Body(mass, pymunk.moment_for_segment(mass, a, b, _SEESAW_THICK_M))
        body.position = pivot
        body.angle = plan.amount  # the near end rests on the ground, the far end in the air
        body.center_of_gravity = (-0.04 * plan.size, 0.0)  # so it settles that way round
        shape = pymunk.Segment(body, a, b, _SEESAW_THICK_M)
        static = self._space.static_body
        hinge = pymunk.PivotJoint(static, body, pivot)
        stop = pymunk.RotaryLimitJoint(static, body, -plan.amount, plan.amount)
        return Live(plan, ground, [body], [shape], [hinge, stop], pivot=pivot)

    def _build_bridge(self, plan: Obstacle) -> Live:
        gen = self.generator
        left = (plan.start, gen.hill_height(plan.start))
        right = (plan.end, gen.hill_height(plan.end))
        span = plan.end - plan.start
        count = max(1, math.ceil(span / (PLANK_M + PLANK_GAP_M)))
        step = span / count
        live = Live(plan, left[1])
        for k in range(count):
            u0, u1 = k * step, (k + 1) * step - PLANK_GAP_M
            p = _along(left, right, (u0 + u1) / 2 / span)
            body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
            body.position = (p[0], p[1] - PLANK_THICK_M)
            body.angle = math.atan2(right[1] - left[1], span)
            half = (u1 - u0) / 2
            shape = pymunk.Segment(body, (-half, 0.0), (half, 0.0), PLANK_THICK_M)
            live.bodies.append(body)
            live.shapes.append(shape)
            live.planks.append(Plank(body, shape))
        return live

    def _build_pendulum(self, plan: Obstacle) -> Live:
        ground = self.generator.height(plan.x)
        anchor = (plan.x, ground + BALL_OVER_GROUND_M + plan.size)
        body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        shape = pymunk.Circle(body, BALL_RADIUS_M)
        return Live(plan, ground, [body], [shape], pivot=anchor)

    def _build_crusher(self, plan: Obstacle) -> Live:
        gen = self.generator
        half = plan.size / 2
        lowest = min(gen.height(plan.x + d) for d in (-half, -half / 2, 0.0, half / 2, half))
        body = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
        shape = pymunk.Poly.create_box_bb(body, pymunk.BB(-half, 0.0, half, SHAFT_M))
        return Live(plan, gen.height(plan.x), [body], [shape], level=lowest + 0.02)

    def _remove(self, live: Live) -> None:
        self._space.remove(*live.joints, *live.shapes, *live.bodies)

    # ---- driving ---------------------------------------------------------------------------

    def _swing(self, live: Live, t: float) -> None:
        plan = live.plan
        angle, rate = swing(plan, t)
        ax, ay = live.pivot
        body = live.bodies[0]
        body.position = (ax + plan.size * math.sin(angle), ay - plan.size * math.cos(angle))
        body.velocity = (
            plan.size * rate * math.cos(angle),
            plan.size * rate * math.sin(angle),
        )

    def _crush(self, live: Live, t: float) -> None:
        height, speed = lift(live.plan, t)
        body = live.bodies[0]
        body.position = (live.plan.x, live.level + height)
        body.velocity = (0.0, speed)

    def _crumble(self, live: Live, t: float) -> list[Clatter]:
        out: list[Clatter] = []
        delay = live.plan.amount
        for plank in live.planks:
            if plank.falling:
                continue
            if plank.touched_at is None:
                if _touched_by_vehicle(plank.body):
                    plank.touched_at = t
                continue
            if t - plank.touched_at >= delay:
                plank.falling = True
                body = plank.body
                body.body_type = pymunk.Body.DYNAMIC
                body.mass = _PLANK_KG
                body.moment = pymunk.moment_for_segment(
                    _PLANK_KG, plank.shape.a, plank.shape.b, PLANK_THICK_M
                )
                out.append(Clatter(ObstacleKind.BRIDGE, body.position.x))
        return out

    # ---- queries ---------------------------------------------------------------------------

    def hits(self, point: tuple[float, float], radius: float) -> bool:
        """True if a circle at ``point`` touches any obstacle (balloons burst on them)."""
        x = point[0]
        for live in self.live.values():
            if not live.plan.start - 2.0 <= x <= live.plan.end + 2.0:
                continue
            for shape in live.shapes:
                if shape.point_query(point).distance <= radius:
                    return True
        return False


def _along(a: tuple[float, float], b: tuple[float, float], u: float) -> tuple[float, float]:
    return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)


_VEHICLE_TYPES = (CollisionType.VEHICLE, CollisionType.CORE)


def _touched_by_vehicle(body: pymunk.Body) -> bool:
    """True if a vehicle part touches ``body`` (a falling plank doesn't set off the next)."""
    found: list[bool] = []

    def look(arbiter: pymunk.Arbiter) -> None:
        if any(s.collision_type in _VEHICLE_TYPES for s in arbiter.shapes):
            found.append(True)

    body.each_arbiter(look)
    return bool(found)
