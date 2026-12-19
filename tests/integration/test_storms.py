"""Lightning bursts balloons and drains the battery of anything high under a storm."""

import pymunk

from tests.factories import make_buggy
from torque.config import Config, GameRules
from torque.domain.design import LinkKind, VehicleDesign
from torque.physics.session import RunSession
from torque.physics.storms import StormCloud, Strike, TargetKind

SEED = 7
PATIENT = Config(rules=GameRules(stuck_window_s=60.0, battery_range_m=0.0))
"""Held still under a cloud, a vehicle must not count as stuck; with no distance drain, only
lightning and motors use the battery."""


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


def _first_cloud(session: RunSession) -> StormCloud:
    return session.storms.clouds_between(0.0, 2000.0)[0]


def _hold_at(session: RunSession, x: float, y: float) -> None:
    """Pin every body so the core sits at (x, y), at rest."""
    core = session.vehicle.core.body.position
    dx, dy = x - core.x, y - core.y
    session.terrain.update(x)
    for body in session.world.space.bodies:
        if body.body_type == pymunk.Body.DYNAMIC:
            body.position += (dx, dy)
            body.velocity = (0.0, 0.0)
            body.angular_velocity = 0.0


def test_a_balloon_under_a_storm_is_struck_burst_and_the_battery_drained() -> None:
    session = RunSession(_kite(), SEED, PATIENT)
    kite = session.vehicle
    cloud = _first_cloud(session)
    count = len(kite.balloons)
    struck: list[Strike] = []
    while not struck and session.time < 2 * cloud.period and not session.is_over:
        _hold_at(session, cloud.center_x(session.time), cloud.base - 1.6)
        session.step()
        struck = [s for s in session.take_strikes() if s.cloud == cloud]
    assert struck
    assert struck[0].target is TargetKind.BALLOON
    assert len(kite.balloons) == count - 1
    assert len(kite.popped) == 1
    assert kite.energy_fraction < 0.85


def test_a_buggy_driving_under_a_storm_is_never_struck() -> None:
    session = RunSession(make_buggy(), SEED, PATIENT)
    cloud = _first_cloud(session)
    x = cloud.x - 10.0
    _hold_at(session, x, session.terrain.generator.height(x) + 1.8)
    targets = set()
    while session.time < 3 * cloud.period and not session.is_over:
        session.step()
        targets |= {s.target for s in session.take_strikes()}
    assert TargetKind.GROUND in targets
    assert targets == {TargetKind.GROUND}
    assert session.vehicle.energy_fraction > 0.75  # motors only: a strike burns 0.2+
