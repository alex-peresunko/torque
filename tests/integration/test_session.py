from dataclasses import replace

import pytest

from tests.factories import make_buggy
from tests.integration.sim import FLAT
from torque.config import Config, GameRules
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG
from torque.physics.session import (
    EndReason,
    FixedStepper,
    InvalidDesignError,
    RunSession,
    ThrottleMode,
)

CFG = Config(terrain=FLAT)


def test_invalid_design_is_rejected() -> None:
    with pytest.raises(InvalidDesignError):
        RunSession(VehicleDesign(), seed=1, config=CFG)


def test_auto_mode_drives_and_tracks_distance() -> None:
    session = RunSession(make_buggy(), seed=1, config=CFG)
    session.run_for(5.0)
    assert not session.is_over
    assert session.distance > 15.0
    assert session.speed > 3.0
    assert session.time == pytest.approx(5.0)


def test_manual_mode_idle_gets_stuck() -> None:
    session = RunSession(make_buggy(), seed=1, config=CFG)
    assert session.toggle_throttle_mode() is ThrottleMode.MANUAL
    session.run_for(10.0)
    assert session.result is not None
    assert session.result.reason is EndReason.STUCK
    assert session.result.time_s == pytest.approx(CFG.rules.stuck_window_s, abs=0.05)


def test_manual_throttle_moves_vehicle() -> None:
    session = RunSession(make_buggy(), seed=1, config=CFG)
    session.toggle_throttle_mode()
    session.set_manual_throttle(5.0)  # clamped
    assert session.manual_throttle == 1.0
    session.run_for(3.0)
    assert session.distance > 8.0


def test_out_of_energy_ends_run() -> None:
    cfg = replace(CFG, rules=GameRules(battery_capacity_j=2_000.0))
    session = RunSession(make_buggy(), seed=1, config=cfg)
    session.run_for(60.0)
    assert session.result is not None
    assert session.result.reason is EndReason.OUT_OF_ENERGY
    assert session.result.distance_m > 1.0


def test_core_hitting_ground_ends_run() -> None:
    design = VehicleDesign(name="flop")
    core = design.add_node(0.0, 2.5, is_core=True)
    base = design.add_node(0.0, 0.45)
    design.connect(core.id, base.id, LinkKind.BEAM)  # an unbraced pole falls over
    design.change_ballast(core.id, 5)
    session = RunSession(design, seed=1, config=CFG)
    session.run_for(10.0)
    assert session.result is not None
    assert session.result.reason is EndReason.CORE_HIT_GROUND


def test_fell_apart_ends_run() -> None:
    weak = replace(DEFAULT_CATALOG, joints=replace(DEFAULT_CATALOG.joints, beam_n=20.0))
    session = RunSession(make_buggy(), seed=1, config=CFG, catalog=weak)
    session.run_for(20.0)
    assert session.result is not None
    assert session.result.reason in {EndReason.FELL_APART, EndReason.CORE_HIT_GROUND}


def test_abort_freezes_result_and_stops_stepping() -> None:
    session = RunSession(make_buggy(), seed=1, config=CFG)
    session.run_for(1.0)
    session.abort()
    assert session.result is not None
    assert session.result.reason is EndReason.USER_ABORT
    t = session.time
    session.step()
    assert session.time == t
    session.abort()  # idempotent
    assert session.result.reason is EndReason.USER_ABORT
    assert EndReason.USER_ABORT.description


def test_same_seed_and_inputs_are_deterministic() -> None:
    a = RunSession(make_buggy(), seed=5, config=Config())
    b = RunSession(make_buggy(), seed=5, config=Config())
    a.run_for(6.0)
    b.run_for(6.0)
    assert a.vehicle.position == b.vehicle.position


def test_fixed_stepper_caps_and_carries_remainder() -> None:
    stepper = FixedStepper(dt=0.01, max_substeps=5)
    assert stepper.consume(0.025) == 2
    assert stepper.consume(0.005) == 1  # 0.005 carried + 0.005
    assert stepper.consume(10.0) == 5  # capped, excess dropped
    assert stepper.consume(0.0) <= 1


def test_fixed_stepper_fast_forward_runs_more_of_the_same_steps() -> None:
    stepper = FixedStepper(dt=0.01, max_substeps=5)
    assert stepper.consume(0.02, speed=4) == 8
    assert stepper.consume(10.0, speed=4) == 20  # the cap scales with the speed


def test_thrust_and_actuator_controls_reach_the_vehicle() -> None:
    design = make_buggy()
    top = design.links[0]
    design.add_thruster(top.id, top.b)
    session = RunSession(design, seed=1, config=CFG)
    session.set_thrust(True)
    assert session.toggle_actuators()
    session.run_for(0.5)
    assert session.vehicle.thrust and session.vehicle.actuators_on
    assert any(t.firing for t in session.vehicle.thrusters.values())
    session.abort()
    session.set_thrust(True)
    assert not session.vehicle.thrust
    assert session.toggle_actuators()  # frozen once over


def test_the_world_moves_on_after_the_end_without_changing_the_result() -> None:
    session = RunSession(make_buggy(), seed=1, config=CFG)
    session.run_for(1.0)
    session._end(EndReason.CORE_HIT_GROUND)
    result = session.result
    steps = session.steps
    x = session.vehicle.position[0]
    for _ in range(60):
        session.step()  # does nothing once over
    assert session.vehicle.position[0] == x
    for _ in range(60):
        session.aftermath_step()
    assert session.vehicle.position[0] != x  # still rolling for the show
    assert session.result is result
    assert session.steps == steps
