"""Fuel boxes refill the battery during a run, deterministically."""

from tests.factories import make_buggy
from tests.integration.sim import FLAT
from tests.integration.test_run_sounds import Recorder
from torque.config import Config, GameRules
from torque.game.audio.run_sounds import RunSounds
from torque.physics.replay import replay
from torque.physics.session import EndReason, RunSession

SMALL = 30_000.0
"""A battery that gets the test buggy past the first box but not much further (motor
work only: no distance drain, so the numbers stay put)."""


def _config(refill: float) -> Config:
    return Config(
        terrain=FLAT,
        rules=GameRules(battery_capacity_j=SMALL, fuel_refill_fraction=refill, battery_range_m=0.0),
    )


def _run(config: Config) -> RunSession:
    session = RunSession(make_buggy(), 1, config)
    while not session.is_over and session.time < 90:
        session.step()
    return session


def test_a_fuel_box_refills_the_battery_and_takes_the_vehicle_further() -> None:
    with_fuel = _run(_config(1.0))
    without = _run(_config(0.0))
    assert with_fuel.last_refuel_time is not None
    assert with_fuel.fuel.next_after(0.0).zone_index > 1
    assert without.result is not None
    assert without.result.reason is EndReason.OUT_OF_ENERGY
    assert with_fuel.distance > without.distance + 30.0


def test_refuel_never_overfills() -> None:
    session = RunSession(make_buggy(), 1, _config(1.0))
    session.vehicle.refuel(5.0)
    assert session.vehicle.energy_j == SMALL


def test_runs_with_fuel_boxes_replay_exactly() -> None:
    config = _config(1.0)
    live = _run(config)
    live.abort()
    assert live.result is not None
    assert replay(make_buggy(), 1, live.inputs, config).distance_m == live.result.distance_m


def test_taking_a_box_plays_the_refuel_sound() -> None:
    audio = Recorder()
    session = RunSession(make_buggy(), 1, _config(1.0))
    sounds = RunSounds(audio, session)
    while session.last_refuel_time is None and session.time < 60:
        session.step()
        sounds.update(1 / 120)
    assert "refuel" in audio.played
    assert session.take_refuels() == []
