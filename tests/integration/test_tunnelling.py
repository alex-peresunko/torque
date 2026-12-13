"""Parts moving faster than the ground's thickness per step must not fall through it."""

import pytest

from tests.factories import make_buggy
from torque.config import Config
from torque.physics.session import EndReason, RunSession

CFG = Config()


@pytest.mark.parametrize("speed", [80.0, 150.0])
def test_a_vehicle_slammed_into_the_ground_stays_on_top(speed: float) -> None:
    session = RunSession(make_buggy(), 7, CFG)
    parts = session.vehicle.round_parts()
    for body, _ in parts:
        body.velocity = (0.0, -speed)
    for _ in range(240):
        session.step()
        for body, _ in parts:
            ground = session.terrain.surface_y(body.position.x)
            assert ground is not None
            assert body.position.y >= ground - 1e-6
    assert session.tunnel_fixes > 0
    assert session.result is not None
    assert session.result.reason is EndReason.CORE_HIT_GROUND


def test_normal_driving_never_needs_the_fix() -> None:
    session = RunSession(make_buggy(), 42, CFG)
    session.run_for(40.0)
    assert session.tunnel_fixes == 0
