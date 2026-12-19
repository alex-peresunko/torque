"""The battery runs down with distance and with running motors, grip or no grip."""

from dataclasses import replace

import pytest

from tests.factories import make_buggy
from tests.integration.sim import FLAT, make_sim
from tests.integration.test_rockets import _rocket_sled
from torque.config import Config, GameRules
from torque.domain.design import VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, WheelSize
from torque.physics.session import RunSession

CFG = Config(terrain=FLAT)


def _used_share(session: RunSession) -> float:
    v = session.vehicle
    return 1.0 - v.energy_j / v.battery_capacity_j


def test_forward_distance_costs_its_share_of_the_range() -> None:
    session = RunSession(make_buggy(), seed=1, config=CFG)
    session.run_for(4.0)
    distance_share = session.distance / CFG.rules.battery_range_m
    # the distance alone accounts for its share; the motors draw more on top
    assert _used_share(session) > distance_share + 0.01


def test_distance_alone_drains_without_motor_work() -> None:
    no_motor = replace(DEFAULT_CATALOG.motor_wheel, spin_draw=0.0)
    catalog = replace(DEFAULT_CATALOG, motor_wheel=no_motor)
    endless_cfg = replace(CFG, rules=GameRules(battery_range_m=0.0))
    with_range = RunSession(make_buggy(), seed=1, config=CFG, catalog=catalog)
    endless = RunSession(make_buggy(), seed=1, config=endless_cfg, catalog=catalog)
    with_range.run_for(3.0)
    endless.run_for(3.0)
    extra = _used_share(with_range) - _used_share(endless)
    assert extra == pytest.approx(with_range.distance / CFG.rules.battery_range_m, rel=0.1)


def test_a_full_battery_never_covers_the_range() -> None:
    rules = GameRules(battery_range_m=40.0)
    session = RunSession(make_buggy(), seed=1, config=replace(CFG, rules=rules))
    session.fuel.collect = lambda points: []  # type: ignore[method-assign]  # no refills
    while session.vehicle.has_energy and session.time < 30.0:
        session.step()
    assert not session.vehicle.has_energy
    assert session.distance < 40.0


def test_a_wheel_spinning_in_the_air_still_draws_charge() -> None:
    sim = make_sim(make_buggy(), drop_height=50.0)
    sim.vehicle.set_throttle(1.0)
    sim.run(1.0)  # still falling: the wheels spin up with nothing to push on
    used = sim.vehicle.battery_capacity_j - sim.vehicle.energy_j
    spec = DEFAULT_CATALOG.motor_wheel
    assert used > 0.2 * spec.spin_draw * spec.max_torque * spec.max_rate


def test_a_flat_battery_cannot_light_a_rocket() -> None:
    sim = make_sim(_rocket_sled(1))
    sim.vehicle.drain(1.0)
    assert sim.vehicle.ignite_next() is None
    sim.vehicle.refuel(1.0)
    assert sim.vehicle.ignite_next() is not None


def test_battery_packs_stretch_the_range() -> None:
    plain = make_buggy()
    packed = make_buggy()
    node = next(n for n in packed.nodes if not n.is_core)
    packed.change_batteries(node.id, 2)
    rules = GameRules(battery_range_m=40.0)
    runs = []
    for design in (plain, packed):
        session = RunSession(design, seed=1, config=replace(CFG, rules=rules))
        session.fuel.collect = lambda points: []  # type: ignore[method-assign]  # no refills
        while session.vehicle.has_energy and session.time < 60.0:
            session.step()
        runs.append(session.distance)
    assert runs[1] > runs[0] * 1.5


def _per_metre(design: VehicleDesign, seconds: float = 6.0) -> float:
    """Joules the design uses per metre driven over flat ground, no refills."""
    session = RunSession(design, seed=1, config=CFG)
    session.fuel.collect = lambda points: []  # type: ignore[method-assign]
    session.run_for(seconds)
    v = session.vehicle
    return (v.battery_capacity_j - v.energy_j) / session.distance


def _with_wheels(size: WheelSize, motors: int) -> VehicleDesign:
    d = make_buggy(motors=False)
    for i, wheel in enumerate(d.wheels):
        wheel.size = size
        if i < motors:
            wheel.kind = WheelKind.MOTOR
    return d


def test_every_extra_motor_drains_more() -> None:
    one = _per_metre(_with_wheels(WheelSize.MEDIUM, 1))
    two = _per_metre(_with_wheels(WheelSize.MEDIUM, 2))
    assert two > one * 1.1


def test_a_bigger_wheel_carries_a_thirstier_motor() -> None:
    small = _per_metre(_with_wheels(WheelSize.SMALL, 2))
    large = _per_metre(_with_wheels(WheelSize.LARGE, 2))
    assert large > small * 1.1
