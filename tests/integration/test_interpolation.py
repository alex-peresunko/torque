"""Drawing between physics steps must never change the simulation."""

import pytest

from tests.factories import make_buggy
from torque.config import Config
from torque.physics.interpolation import PoseHistory
from torque.physics.session import FixedStepper, RunSession


def _snapshot_poses(session: RunSession) -> list[tuple[float, float, float]]:
    return [(b.position.x, b.position.y, b.angle) for b in session.world.space.bodies]


def test_blending_restores_the_exact_poses() -> None:
    session = RunSession(make_buggy(), seed=5, config=Config())
    poses = PoseHistory(session.world.space)
    session.run_for(1.0)
    poses.snapshot()
    session.step()
    before = _snapshot_poses(session)
    with poses.blended(0.5):
        assert _snapshot_poses(session) != before
    assert _snapshot_poses(session) == before


def test_blended_position_lies_between_the_last_two_steps() -> None:
    session = RunSession(make_buggy(), seed=5, config=Config())
    poses = PoseHistory(session.world.space)
    session.run_for(1.0)
    core = session.vehicle.core.body
    start = core.position.x
    poses.snapshot()
    session.step()
    end = core.position.x
    assert poses.position(core, 0.0)[0] == pytest.approx(start)
    assert poses.position(core, 1.0)[0] == pytest.approx(end)
    assert start < poses.position(core, 0.5)[0] < end
    with poses.blended(0.25):
        assert core.position.x == pytest.approx(start + (end - start) * 0.25)


def test_drawing_blended_frames_keeps_runs_deterministic() -> None:
    plain = RunSession(make_buggy(), seed=5, config=Config())
    drawn = RunSession(make_buggy(), seed=5, config=Config())
    poses = PoseHistory(drawn.world.space)
    for _ in range(600):
        plain.step()
        poses.snapshot()
        drawn.step()
        with poses.blended(0.37):
            pass
    assert plain.vehicle.position == drawn.vehicle.position
    assert plain.distance == drawn.distance


def test_stepper_alpha_is_the_leftover_fraction_of_a_step() -> None:
    stepper = FixedStepper(dt=0.01, max_substeps=5)
    assert stepper.consume(0.025) == 2
    assert stepper.alpha == pytest.approx(0.5)
