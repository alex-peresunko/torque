"""Cave roofs and cliffs are solid, and a driver who touches them crashes."""

import pymunk

from tests.factories import make_buggy
from torque.config import Config
from torque.domain.design import LinkKind, VehicleDesign
from torque.physics.session import EndReason, RunSession
from torque.physics.terrain.caves import Cave

SEED = 7


def _kite() -> VehicleDesign:
    d = VehicleDesign(name="kite")
    a, b = d.add_node(-0.8, 0.2), d.add_node(0.8, 0.2)
    core = d.add_node(0.0, 0.8, is_core=True)
    d.connect(a.id, b.id, LinkKind.BEAM)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    for node in (a, b, core):
        d.add_balloon(node.id)
    return d


def _first_cave(session: RunSession) -> Cave:
    gen = session.terrain.generator
    return next(z.cave for i in range(1, 20) if (z := gen.plan.zone(i)).cave is not None)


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


def test_balloons_rising_into_the_roof_all_burst() -> None:
    session = RunSession(_kite(), SEED, Config())
    kite = session.vehicle
    cave = _first_cave(session)
    gen = session.terrain.generator
    x = cave.start + 12.0
    _move_to(session, x, gen.height(x) + 1.2)
    session.run_for(4.0)
    assert not kite.balloons
    assert len(kite.popped) == 3
    roof = gen.roof(kite.position[0])
    assert roof is not None and kite.position[1] < roof


def test_a_balloon_brushing_a_stalactite_bursts() -> None:
    session = RunSession(_kite(), SEED, Config())
    kite = session.vehicle
    cave = _first_cave(session)
    fang = max(cave.stalactites, key=lambda f: max(h for _, h in f.knots))
    tip_x = max(fang.knots, key=lambda k: k[1])[0]
    roof = session.terrain.generator.roof(tip_x)
    assert roof is not None
    balloon = next(iter(kite.balloons.values()))
    node = kite.nodes[balloon.node_id].body.position
    core = kite.core.body.position
    # push that balloon's top just into the tip of the longest stalactite
    _move_to(
        session,
        tip_x + core.x - node.x,
        roof - balloon.reach - balloon.radius + 0.05 + core.y - node.y,
    )
    session.step()
    assert balloon.balloon_id not in kite.balloons


def test_the_cliff_over_the_mouth_stops_a_high_flyer() -> None:
    session = RunSession(make_buggy(), SEED, Config())
    cave = _first_cave(session)
    gen = session.terrain.generator
    roof = gen.roof(cave.start)
    assert roof is not None
    _move_to(session, cave.start - 4.0, roof + 4.0)
    for body in session.world.space.bodies:
        if body.body_type == pymunk.Body.DYNAMIC:
            body.velocity = (14.0, 3.0)
    session.run_for(1.5)
    assert all(x < cave.start for x, _ in session.vehicle.part_positions())


def test_a_part_shot_up_through_the_roof_in_one_step_is_put_back() -> None:
    session = RunSession(_kite(), SEED, Config())
    cave = _first_cave(session)
    gen = session.terrain.generator
    x = cave.start + 20.0
    roof = gen.roof(x)
    assert roof is not None
    _move_to(session, x, roof - 0.6)
    session.vehicle.core.body.velocity = (0.0, 150.0)  # 1.25 m per step
    session.step()
    assert session.vehicle.core.body.position.y < roof
    assert session.result is not None
    assert session.result.reason is EndReason.CORE_HIT_ROOF


def test_ground_vehicles_drive_through_a_cave() -> None:
    session = RunSession(make_buggy(), SEED, Config())
    cave = _first_cave(session)
    x = cave.start - 15.0
    _move_to(session, x, session.terrain.generator.height(x) + 1.8)  # dropped in clear
    while session.vehicle.position[0] < cave.end + 2.0 and not session.is_over:
        session.step()
    assert session.result is None, session.result
    assert session.vehicle.position[0] > cave.end
