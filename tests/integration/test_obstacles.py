"""Moving obstacles in a run: they collide, they crash a driver they hit, and they are
built ahead of the vehicle and removed behind it."""

from dataclasses import replace

from tests.factories import make_buggy
from torque.config import Config, GameRules
from torque.domain.design import LinkKind, VehicleDesign
from torque.physics.obstacles import BALL_OVER_GROUND_M
from torque.physics.session import EndReason, RunSession
from torque.physics.terrain import ZoneKind
from torque.physics.terrain.gauntlet import Obstacle, ObstacleKind, lift

SEED = 7
PATIENT = Config(rules=GameRules(stuck_window_s=60.0))


def _obstacle(session: RunSession, kind: ObstacleKind) -> Obstacle:
    gen = session.terrain.generator
    zone = next(z for i in range(1, 40) if (z := gen.plan.zone(i)).kind is ZoneKind.GAUNTLET)
    return next(o for o in zone.obstacles if o.kind is kind)


def _move_to(
    session: RunSession, x: float, y: float | None = None, *, floor: float | None = None
) -> None:
    """Carry the vehicle so its core is at ``x`` and at ``y``, or resting just over the
    ``floor`` (the ground, unless given)."""
    vehicle = session.vehicle
    gen = session.terrain.generator
    session.terrain.update(x)
    session.obstacles.update(x, session.time)
    if y is None:
        lowest = min(b.position.y - r for b, r in vehicle.round_parts())
        dy = (gen.height(x) if floor is None else floor) + 0.3 - lowest
    else:
        dy = y - vehicle.core.body.position.y
    dx = x - vehicle.position[0]
    mine = {b for b, _ in vehicle.round_parts()}
    mine |= {lk.body for lk in vehicle.links.values() if lk.body is not None}
    for body in mine:
        body.position += (dx, dy)
        body.velocity = (0.0, 0.0)
        body.angular_velocity = 0.0
    session.terrain.update(x)
    session.obstacles.update(x, session.time)


def test_obstacles_are_built_near_the_vehicle_and_removed_behind_it() -> None:
    session = RunSession(make_buggy(), SEED, PATIENT)
    assert not session.obstacles.live
    seesaw = _obstacle(session, ObstacleKind.SEESAW)
    _move_to(session, seesaw.start - 20.0)
    assert any(live.plan is seesaw for live in session.obstacles.live.values())
    _move_to(session, seesaw.end + 200.0)
    assert not any(live.plan is seesaw for live in session.obstacles.live.values())


def test_a_dropping_crusher_crashes_the_driver_under_it() -> None:
    session = RunSession(make_buggy(), SEED, PATIENT)
    crusher = _obstacle(session, ObstacleKind.CRUSHER)
    # wait until it is up, then park the buggy under it
    while lift(crusher, session.time)[0] < crusher.amount:
        session.world.step()
    _move_to(session, crusher.x)
    session.set_manual_throttle(0.0)
    session.toggle_throttle_mode()
    for _ in range(round(crusher.period * 1.2 / session.world.dt)):
        if session.is_over:
            break
        session.step()
    assert session.result is not None
    assert session.result.reason is EndReason.CORE_HIT_OBSTACLE


def test_bridge_planks_drop_a_moment_after_they_are_touched() -> None:
    session = RunSession(make_buggy(), SEED, PATIENT)
    bridge = _obstacle(session, ObstacleKind.BRIDGE)
    _move_to(session, bridge.x, floor=session.terrain.generator.hill_height(bridge.x))
    session.toggle_throttle_mode()  # manual, no throttle: stand still on the bridge
    live = next(lv for lv in session.obstacles.live.values() if lv.plan is bridge)
    session.run_for(0.5)
    touched = [p for p in live.planks if p.touched_at is not None]
    assert touched and not any(p.falling for p in live.planks)
    session.run_for(bridge.amount)
    assert all(p.falling for p in touched)
    assert session.clatters or session.take_clatters() == []
    session.run_for(3.0)
    assert session.vehicle.position[1] < session.terrain.generator.hill_height(bridge.x) - 2.0


def test_a_seesaw_tips_under_a_vehicle_that_crosses_it() -> None:
    session = RunSession(make_buggy(), SEED, PATIENT)
    seesaw = _obstacle(session, ObstacleKind.SEESAW)
    _move_to(session, seesaw.start - 6.0)
    session.toggle_throttle_mode()
    session.set_manual_throttle(0.35)  # slowly: a fast car jumps off the raised end
    live = next(lv for lv in session.obstacles.live.values() if lv.plan is seesaw)
    plank = live.bodies[0]
    assert plank.angle > 0.0  # near end down
    lowest = plank.angle
    while session.vehicle.position[0] < seesaw.end + 2.0 and not session.is_over:
        session.step()
        lowest = min(lowest, plank.angle)
        assert session.time < 20.0
    assert lowest < 0.0  # it tipped: far end down


def test_the_wrecking_ball_bursts_a_balloon_in_its_path() -> None:
    kite = VehicleDesign(name="kite")
    a, b = kite.add_node(-0.8, 0.2), kite.add_node(0.8, 0.2)
    core = kite.add_node(0.0, 0.8, is_core=True)
    kite.connect(a.id, b.id, LinkKind.BEAM)
    kite.connect(a.id, core.id, LinkKind.BEAM)
    kite.connect(b.id, core.id, LinkKind.BEAM)
    kite.add_balloon(a.id)
    config = replace(PATIENT, terrain=replace(PATIENT.terrain, wind=False))
    session = RunSession(kite, SEED, config)
    ball = _obstacle(session, ObstacleKind.PENDULUM)
    live_ball = None
    _move_to(session, ball.x)
    live_ball = next(lv for lv in session.obstacles.live.values() if lv.plan is ball)
    balloon = next(iter(session.vehicle.balloons.values()))
    centre = live_ball.bodies[0].position
    node = session.vehicle.nodes[balloon.node_id].body.position
    # hang the balloon right where the ball is
    core_y = session.vehicle.core.body.position.y
    _move_to(
        session,
        session.vehicle.position[0] + centre.x - node.x,
        core_y + centre.y - (node.y + balloon.reach),
    )
    session.step()
    assert not session.vehicle.balloons
    assert BALL_OVER_GROUND_M > 0.0
