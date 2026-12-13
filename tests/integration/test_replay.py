from tests.factories import make_buggy
from torque.config import Config
from torque.physics.replay import ReplayDriver, replay
from torque.physics.session import RunSession

CFG = Config()
SEED = 4242


def _scripted_run() -> RunSession:
    """A run with every kind of input, on hilly terrain."""
    session = RunSession(make_buggy(), SEED, CFG)
    session.toggle_throttle_mode()
    for i in range(30 * 120):
        if session.is_over:
            break
        phase = (i // 90) % 4
        session.set_manual_throttle((1.0, 1.0, 0.0, -0.5)[phase])
        session.set_thrust(phase == 1)
        if i == 600:
            session.toggle_actuators()
        if i == 25 * 120:
            session.abort()
        session.step()
    return session


def test_inputs_are_recorded_only_on_change() -> None:
    session = RunSession(make_buggy(), SEED, CFG)
    session.set_manual_throttle(0.0)
    session.set_thrust(False)
    assert session.inputs == []
    session.set_manual_throttle(1.0)
    session.set_manual_throttle(1.0)
    session.step()
    session.set_manual_throttle(0.0)
    assert [(e.step, e.kind.value, e.value) for e in session.inputs] == [
        (0, "throttle", 1.0),
        (1, "throttle", 0.0),
    ]


def test_replay_reproduces_a_recorded_run_exactly() -> None:
    live = _scripted_run()
    assert live.result is not None
    again = replay(make_buggy(), SEED, live.inputs, CFG)
    assert again == live.result


def test_empty_log_is_an_auto_throttle_run() -> None:
    live = RunSession(make_buggy(), SEED, CFG)
    live.run_for(8.0)
    driver = ReplayDriver(make_buggy(), SEED, [], CFG)
    for _ in range(live.steps):
        driver.step()
    assert driver.session.distance == live.distance
    assert driver.session.vehicle.position == live.vehicle.position


def test_replay_stops_at_the_time_cap() -> None:
    result = replay(make_buggy(), SEED, [], CFG, max_time_s=2.0)
    assert result.time_s <= 2.0 + 1e-9
