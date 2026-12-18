"""Mud holds a vehicle back; ice gives its wheels almost nothing to push on."""

from dataclasses import replace

import pymunk

from tests.factories import make_buggy
from torque.config import Config, GameRules
from torque.physics.session import RunSession
from torque.physics.terrain import FeatureKind, ZoneKind
from torque.physics.terrain.pools import Pool

SEED = 7
PATIENT = Config(rules=GameRules(stuck_window_s=60.0))
FLAT = replace(PATIENT, terrain=replace(PATIENT.terrain, wind=False))


def _move_to(session: RunSession, x: float, lift: float = 0.3) -> None:
    """Carry the whole vehicle so it rests just over the ground at ``x``."""
    gen = session.terrain.generator
    session.terrain.update(x)
    vehicle = session.vehicle
    lowest = min(b.position.y - r for b, r in vehicle.round_parts())
    dx = x - vehicle.position[0]
    dy = gen.height(x) + lift - lowest
    for body in session.world.space.bodies:
        if body.body_type == pymunk.Body.DYNAMIC:
            body.position += (dx, dy)
            body.velocity = (0.0, 0.0)
            body.angular_velocity = 0.0
    session.terrain.update(x)


def _first_pit(session: RunSession) -> Pool:
    gen = session.terrain.generator
    zone = next(z for i in range(1, 30) if (z := gen.plan.zone(i)).kind is ZoneKind.BOG)
    return max(gen.pools_between(zone.start, zone.end), key=lambda p: p.end - p.start)


def test_mud_slows_a_buggy_down() -> None:
    def crossing(mud: bool) -> float:
        session = RunSession(make_buggy(), SEED, FLAT)
        pit = _first_pit(session)
        if not mud:
            session.vehicle.water = replace(
                session.vehicle.water, mud_drag_k=0.0, mud_viscous=0.0, mud_density=0.0
            )
        _move_to(session, pit.start - 4.0)
        while session.vehicle.position[0] < pit.end and not session.is_over:
            session.step()
            assert session.time < 30.0
        return session.time

    assert crossing(mud=True) > 1.3 * crossing(mud=False)


def test_wheels_spin_on_ice() -> None:
    def speed_after(icy: bool) -> float:
        session = RunSession(make_buggy(), SEED, FLAT)
        gen = session.terrain.generator
        zone = next(z for i in range(1, 30) if (z := gen.plan.zone(i)).kind is ZoneKind.ICE)
        sheet = max(
            (f for f in zone.features if f.kind is FeatureKind.ICE), key=lambda f: f.end - f.start
        )
        if not icy:
            for chunk in session.terrain.chunks:
                for shape in chunk.shapes:
                    shape.friction = gen.config.friction
        _move_to(session, sheet.start + 1.0)
        if not icy:  # chunks built by the move get ice too: take it off again
            for chunk in session.terrain.chunks:
                for shape in chunk.shapes:
                    shape.friction = gen.config.friction
        x0 = session.vehicle.position[0]
        session.run_for(1.5)
        return session.vehicle.position[0] - x0

    assert speed_after(icy=True) < 0.6 * speed_after(icy=False)
