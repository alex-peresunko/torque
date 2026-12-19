from tests.factories import make_buggy
from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.inputs import InputKind
from torque.domain.sharing import Challenge, decode_challenge, encode_challenge
from torque.physics.replay import ReplayDriver, replay, verify
from torque.physics.session import RunSession

CFG = Config()
SEED = 4242


def _rocket_buggy() -> VehicleDesign:
    design = make_buggy()
    for link in design.links[:2]:
        design.add_thruster(link.id, link.b)
    return design


def _scripted_run() -> RunSession:
    """A run with every kind of input, on hilly terrain."""
    session = RunSession(_rocket_buggy(), SEED, CFG)
    session.toggle_throttle_mode()
    for i in range(30 * 120):
        if session.is_over:
            break
        phase = (i // 90) % 4
        session.set_manual_throttle((1.0, 1.0, 0.0, -0.5)[phase])
        if i in (200, 900):
            session.ignite()
        if i == 600:
            session.toggle_actuators()
        if i == 25 * 120:
            session.abort()
        session.step()
    return session


def test_inputs_are_recorded_only_on_change() -> None:
    session = RunSession(make_buggy(), SEED, CFG)
    session.set_manual_throttle(0.0)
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
    assert sum(e.kind is InputKind.IGNITE for e in live.inputs) == 2
    again = replay(_rocket_buggy(), SEED, live.inputs, CFG)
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


def _challenge(session: RunSession, distance: float | None = None) -> Challenge:
    assert session.result is not None
    return Challenge(
        design=_rocket_buggy(),
        seed=SEED,
        distance_m=session.result.distance_m if distance is None else distance,
        time_s=session.result.time_s,
        inputs=session.inputs,
    )


def test_verify_accepts_an_honest_challenge_and_rejects_an_inflated_one() -> None:
    live = _scripted_run()
    assert verify(_challenge(live), CFG)
    assert not verify(_challenge(live, distance=live.distance + 25.0), CFG)


def test_challenge_inputs_survive_a_share_code() -> None:
    live = _scripted_run()
    shared = decode_challenge(encode_challenge(_challenge(live)))
    assert replay(shared.design, shared.seed, shared.inputs, CFG) == live.result
