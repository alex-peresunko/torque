"""Real-world behaviour of motors, tyres, air, frames and wreckage."""

import math
from dataclasses import replace

import pymunk
import pytest

from tests.factories import make_buggy
from tests.integration.sim import FLAT, Sim, make_sim
from torque.config import PhysicsConfig
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG
from torque.physics.factory import VehicleFactory
from torque.physics.terrain import TerrainGenerator, TerrainStream
from torque.physics.vehicle import Vehicle, grip_share, motor_share
from torque.physics.wind import AirFlow
from torque.physics.world import PhysicsWorld

MOTOR = DEFAULT_CATALOG.motor_wheel
TYRE = DEFAULT_CATALOG.tyre


def _in_space(design: VehicleDesign) -> Sim:
    """The design far from any ground, weightless."""
    world = PhysicsWorld(PhysicsConfig(gravity=0.0))
    terrain = TerrainStream(TerrainGenerator(1, FLAT), world.space)
    vehicle = VehicleFactory().build(design, world.space, 3e5, spawn=(0.0, 500.0))
    return Sim(world, terrain, vehicle)


def _push(vehicle: Vehicle, vx: float) -> None:
    for body in vehicle._bodies():
        body.velocity = (vx, 0.0)


def _roll(vehicle: Vehicle, vx: float) -> None:
    _push(vehicle, vx)
    for w in vehicle.wheels.values():
        w.body.angular_velocity = -vx / w.shape.radius


# ---- motors --------------------------------------------------------------------------------


def test_a_motor_fades_near_its_top_speed_and_brakes_past_it() -> None:
    assert motor_share(-1.0, 1.0, MOTOR) == 1.0  # turned backward: pushes with all it has
    assert motor_share(0.0, 1.0, MOTOR) == 1.0
    assert motor_share(MOTOR.knee, 1.0, MOTOR) == pytest.approx(1.0)
    assert motor_share(0.8, 1.0, MOTOR) == pytest.approx(0.5)
    assert motor_share(1.0, 1.0, MOTOR) == 0.0
    assert 0.0 < motor_share(1.1, 1.0, MOTOR) < motor_share(1.4, 1.0, MOTOR) < MOTOR.brake
    assert motor_share(3.0, 1.0, MOTOR) == MOTOR.brake


def test_an_overdriven_motor_brakes_gently_and_charges_the_battery() -> None:
    catalog = replace(DEFAULT_CATALOG, motor_wheel=replace(MOTOR, spin_draw=0.0))
    sim = make_sim(make_buggy(), catalog=catalog)
    sim.run(1.0)
    top = MOTOR.max_rate * DEFAULT_CATALOG.wheel_sizes.medium.radius
    sim.vehicle.spend(50_000.0)
    before = sim.vehicle.energy_j
    _roll(sim.vehicle, 2.0 * top)
    sim.vehicle.set_throttle(1.0)
    sim.run(0.2)
    assert top < sim.vehicle.velocity[0] < 2.0 * top
    assert sim.vehicle.energy_j > before


def test_braking_never_fills_the_battery_past_full() -> None:
    sim = make_sim(make_buggy())
    sim.run(1.0)
    _roll(sim.vehicle, 12.0)
    sim.vehicle.set_throttle(1.0)
    sim.run(0.5)
    assert sim.vehicle.energy_j <= sim.vehicle.battery_capacity_j


# ---- tyres ---------------------------------------------------------------------------------


def test_a_wheel_in_the_air_keeps_spinning() -> None:
    sim = _in_space(make_buggy(motors=False))
    wheel = next(iter(sim.vehicle.wheels.values()))
    wheel.body.angular_velocity = -10.0
    sim.run(2.0)
    assert wheel.ground_load == 0.0
    assert wheel.body.angular_velocity == pytest.approx(-10.0, rel=0.02)


def test_wheels_feel_the_weight_they_carry() -> None:
    sim = make_sim(make_buggy())
    sim.run(3.0)
    weight = sum(b.mass for b in sim.vehicle._bodies()) * 9.81
    carried = sum(w.ground_load for w in sim.vehicle.wheels.values())
    assert carried == pytest.approx(weight, rel=0.05)


def test_a_spinning_tyre_holds_less_than_a_rolling_one() -> None:
    assert grip_share(0.0, TYRE) == 1.0
    assert TYRE.slip_grip < grip_share(1.5, TYRE) < 1.0
    assert grip_share(20.0, TYRE) == pytest.approx(TYRE.slip_grip)
    sim = make_sim(make_buggy())
    sim.run(1.0)
    wheels = list(sim.vehicle.wheels.values())
    assert all(w.shape.friction == pytest.approx(w.friction) for w in wheels)
    for w in wheels:
        w.body.angular_velocity = -40.0
    sim.run(2 * sim.world.dt)
    assert all(w.slip > TYRE.slip_full for w in wheels)
    assert all(w.shape.friction < 0.85 * w.friction for w in wheels)


# ---- air -----------------------------------------------------------------------------------


def test_nothing_drifts_faster_than_the_wind() -> None:
    sim = _in_space(make_buggy())
    sim.vehicle.air = AirFlow(-10.0, 0.0, ground=0.0)
    wind = sim.vehicle.air.at(500.0)[0]
    sim.run(60.0)
    assert wind <= sim.vehicle.velocity[0] < 0.8 * wind


def test_lost_parts_do_not_slow_the_vehicle() -> None:
    sim = _in_space(make_buggy())
    wheel = next(iter(sim.vehicle.wheels.values()))
    sim.vehicle._detach(wheel)
    _push(sim.vehicle, 0.0)
    wheel.body.velocity = (-30.0, 0.0)
    sim.run(1.0)
    assert sim.vehicle.velocity[0] == pytest.approx(0.0, abs=1e-6)
    assert -30.0 < wheel.body.velocity.x < -15.0  # the air slows it alone


def test_a_balloon_craft_finds_its_ceiling() -> None:
    d = VehicleDesign(name="kite")
    a, b = d.add_node(-0.5, 0.2), d.add_node(0.5, 0.2)
    core = d.add_node(0.0, 0.8, is_core=True)
    for p, q in ((a, b), (a, core), (b, core)):
        d.connect(p.id, q.id, LinkKind.BEAM)
    for node in (a, b, core):
        d.add_balloon(node.id)
    sim = make_sim(d)
    sim.run(30.0)
    height = sim.vehicle.position[1]
    assert 15.0 < height < 40.0
    assert abs(sim.vehicle.velocity[1]) < 0.5


# ---- frames and wreckage -------------------------------------------------------------------


def test_a_frame_without_wheels_scrapes_to_a_stop() -> None:
    d = VehicleDesign(name="sledge")
    a, b = d.add_node(-1.0, 0.1), d.add_node(1.0, 0.1)
    core = d.add_node(0.0, 1.0, is_core=True)
    for p, q in ((a, b), (a, core), (b, core)):
        d.connect(p.id, q.id, LinkKind.BEAM)
    sim = make_sim(d)
    sim.run(1.0)
    start = sim.vehicle.position[0]
    _push(sim.vehicle, 5.0)
    sim.run(3.0)
    # friction 0.63: about v^2 / (2 * mu * g) = 2 m
    assert sim.vehicle.position[0] - start < 4.0
    assert abs(sim.vehicle.velocity[0]) < 0.05


def test_nodes_turn_with_the_frame() -> None:
    sim = _in_space(make_buggy())
    centre = sim.vehicle.core.body.position
    for body in sim.vehicle._bodies():
        r = body.position - centre
        body.angular_velocity = 2.0
        body.velocity = (-2.0 * r.y, 2.0 * r.x)
    sim.run(1.0)
    mount = sim.vehicle.core.mount
    assert mount is not None
    assert sim.vehicle.core.body.angle == pytest.approx(mount.a.angle + mount.phase, abs=0.02)


def test_a_node_is_bolted_to_another_beam_when_its_own_breaks() -> None:
    sim = make_sim(make_buggy())
    vehicle = sim.vehicle
    node = vehicle.core
    seen: list[pymunk.Body] = []
    while node.mount is not None:
        seen.append(node.mount.a)
        old = node.mount
        vehicle._break(next(lk for lk in vehicle.links.values() if lk.body is old.a))
        vehicle._rehome_motors()
        assert old not in sim.world.space.constraints
    assert len(seen) == 2  # both of the core's beams, then it hangs free


def test_a_lost_wheel_becomes_solid_once_it_is_clear() -> None:
    sim = _in_space(make_buggy())
    vehicle = sim.vehicle
    rear, front = vehicle.wheels.values()
    vehicle._detach(rear)
    sim.run(0.1)
    assert rear.shape.filter.group == front.shape.filter.group  # still overlaps its node
    rear.body.velocity = (-5.0, 0.0)
    sim.run(1.0)
    assert rear.shape.filter.group != front.shape.filter.group
    rear.body.velocity = (15.0, 0.0)
    sim.run(1.0)
    assert vehicle.velocity[0] > 0.3  # it came back and hit the vehicle
    assert math.isfinite(rear.body.position.x)
