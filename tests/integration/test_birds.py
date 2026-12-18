"""Birds burst the balloons they fly into, and nothing else."""

import pymunk

from tests.factories import make_buggy
from torque.config import Config, GameRules
from torque.domain.design import LinkKind, VehicleDesign
from torque.physics.birds import Flock, Peck
from torque.physics.session import RunSession

SEED = 7
PATIENT = Config(rules=GameRules(stuck_window_s=60.0))


def _kite() -> VehicleDesign:
    d = VehicleDesign(name="kite")
    a, b = d.add_node(-0.8, 0.2), d.add_node(0.8, 0.2)
    core = d.add_node(0.0, 0.8, is_core=True)
    d.connect(a.id, b.id, LinkKind.BEAM)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    for node in (a, b):
        d.add_balloon(node.id)
    return d


def _first_flock(session: RunSession) -> Flock:
    return session.birds.flocks_between(0.0, 2000.0)[0]


def _hold_at(session: RunSession, x: float, y: float) -> None:
    core = session.vehicle.core.body.position
    dx, dy = x - core.x, y - core.y
    session.terrain.update(x)
    for body in session.world.space.bodies:
        if body.body_type == pymunk.Body.DYNAMIC:
            body.position += (dx, dy)
            body.velocity = (0.0, 0.0)
            body.angular_velocity = 0.0


def test_a_flock_flying_through_a_balloon_bursts_it() -> None:
    session = RunSession(_kite(), SEED, PATIENT)
    flock = _first_flock(session)
    kite = session.vehicle
    count = len(kite.balloons)
    # wait in the middle of the sweep, with the balloons at the flock's height
    hill = session.terrain.generator.hill_height(flock.x)
    pecks: list[Peck] = []
    sweep = 6.3 / flock.rate
    while not pecks and session.time < sweep and not session.is_over:
        _hold_at(session, flock.x, hill + flock.height - 1.2)
        session.step()
        pecks = session.take_pecks()
    assert pecks
    assert len(kite.balloons) < count
    assert len(kite.popped) == count - len(kite.balloons)


def test_birds_never_touch_a_vehicle_without_balloons() -> None:
    session = RunSession(make_buggy(), SEED, PATIENT)
    flock = _first_flock(session)
    hill = session.terrain.generator.hill_height(flock.x)
    for _ in range(round(6.3 / flock.rate / session.world.dt)):
        _hold_at(session, flock.x, hill + flock.height)
        session.step()
        assert not session.take_pecks()
    assert session.vehicle.broken_count == 0
