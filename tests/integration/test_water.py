"""River water: beams float, heavy frames sink, wheels paddle, and a driver held under drowns."""

from dataclasses import replace

import pymunk

from tests.factories import make_buggy
from torque.config import Config, GameRules
from torque.domain.design import LinkKind, VehicleDesign
from torque.physics.session import EndReason, RunSession
from torque.physics.terrain import ZoneKind
from torque.physics.terrain.pools import Pool
from torque.physics.tricks import Trick, TrickTracker

SEED = 7
PATIENT = Config(rules=GameRules(stuck_window_s=60.0))


def _raft() -> VehicleDesign:
    """A light frame of beams around the core: it floats."""
    d = VehicleDesign(name="raft")
    a, b = d.add_node(-1.5, 0.3), d.add_node(1.5, 0.3)
    core = d.add_node(0.0, 0.8, is_core=True)
    d.connect(a.id, b.id, LinkKind.BEAM)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    return d


def _anchor() -> VehicleDesign:
    """The same frame with ballast on both feet: it sinks."""
    d = _raft()
    for node in d.nodes[:2]:
        d.change_ballast(node.id, 5)
    return d


def _first_pool(session: RunSession) -> Pool:
    gen = session.terrain.generator
    zone = next(z for i in range(1, 30) if (z := gen.plan.zone(i)).kind is ZoneKind.RIVER)
    return max(gen.pools_between(zone.start, zone.end), key=lambda p: p.end - p.start)


def _move_to(session: RunSession, x: float, y: float) -> None:
    """Carry the whole vehicle so its core sits at (x, y), at rest."""
    core = session.vehicle.core.body.position
    dx, dy = x - core.x, y - core.y
    session.terrain.update(x)
    for body in session.world.space.bodies:
        if body.body_type == pymunk.Body.DYNAMIC:
            body.position += (dx, dy)
            body.velocity = (0.0, 0.0)
            body.angular_velocity = 0.0


def _drop_in(design: VehicleDesign, depth: float = 0.2) -> tuple[RunSession, Pool]:
    session = RunSession(design, SEED, PATIENT)
    pool = _first_pool(session)
    _move_to(session, (pool.start + pool.end) / 2, pool.level - depth)
    return session, pool


def test_a_beam_raft_floats_at_the_surface() -> None:
    session, pool = _drop_in(_raft(), depth=0.8)
    session.run_for(6.0)
    assert not session.is_over
    y = session.vehicle.position[1]
    assert abs(y - pool.level) < 0.6
    assert session.under_s == 0.0


def test_a_ballasted_frame_sinks_and_the_driver_drowns() -> None:
    session, pool = _drop_in(_anchor())
    for _ in range(round(8.0 / session.world.dt)):
        if session.is_over:
            break
        session.step()
    assert session.result is not None
    assert session.result.reason in (EndReason.DROWNED, EndReason.CORE_HIT_GROUND)
    assert session.vehicle.position[1] < pool.level


def test_the_driver_runs_out_of_air_only_while_under() -> None:
    session, _ = _drop_in(_anchor(), depth=1.0)
    session.run_for(1.0)
    assert not session.is_over
    assert 0.0 < session.breath < 1.0


def test_floating_does_not_count_as_air() -> None:
    session, _ = _drop_in(_raft(), depth=0.5)
    tricks = TrickTracker(session.vehicle)
    landed: list[Trick] = []
    for _ in range(round(4.0 / session.world.dt)):
        session.step()
        landed += tricks.step(session.world.dt)
    assert landed == []


def test_spinning_wheels_paddle_forward() -> None:
    # without gravity nothing floats or sinks, so only the paddling moves the buggy
    weightless = replace(PATIENT, physics=replace(PATIENT.physics, gravity=0.0))
    session = RunSession(make_buggy(), SEED, weightless)
    pool = _first_pool(session)
    _move_to(session, (pool.start + pool.end) / 2 - 2.0, pool.level - 0.2)
    x0 = session.vehicle.position[0]
    session.run_for(2.0)
    assert session.vehicle.position[0] > x0 + 0.5


def test_splashes_are_noted_when_parts_hit_the_water() -> None:
    session, pool = _drop_in(_raft(), depth=-2.5)
    session.run_for(2.0)
    splashes = session.take_splashes()
    assert splashes
    assert all(abs(level - pool.level) < 1e-9 and not mud for _, level, _, mud in splashes)
    assert session.take_splashes() == []
