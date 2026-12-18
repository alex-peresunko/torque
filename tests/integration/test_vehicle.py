import math
from dataclasses import replace

from tests.factories import make_buggy
from tests.integration.sim import Sim, make_sim
from torque.domain.design import LinkKind
from torque.domain.parts import DEFAULT_CATALOG, TyreSpec
from torque.physics.factory import VehicleFactory


def test_spawn_rests_lowest_point_at_clearance() -> None:
    design = make_buggy()
    assert VehicleFactory().lowest_point(design) == 0.0
    sim = make_sim(design)
    wheel_y = min(w.body.position.y - w.shape.radius for w in sim.vehicle.wheels.values())
    assert math.isclose(wheel_y, 0.15, abs_tol=1e-9)


def test_buggy_drives_forward_on_flat_ground() -> None:
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(1.0)
    sim.run(8.0)
    assert sim.vehicle.position[0] > 20.0
    assert not sim.vehicle.broken_links
    assert sim.vehicle.energy_j < sim.vehicle.battery_capacity_j


def test_reverse_throttle_drives_backward() -> None:
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(-1.0)
    sim.run(2.0)
    assert sim.vehicle.position[0] < -2.0


def test_zero_throttle_coasts_and_free_wheels_dont_drive() -> None:
    sim = make_sim(make_buggy(motors=False))
    sim.vehicle.set_throttle(1.0)
    sim.run(3.0)
    assert abs(sim.vehicle.position[0]) < 0.2
    assert sim.vehicle.energy_j == sim.vehicle.battery_capacity_j
    assert not sim.vehicle.core_has_drive()


def test_truss_stays_rigid_while_driving() -> None:
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(1.0)
    sim.run(5.0)
    for link in sim.vehicle.links.values():
        a = sim.vehicle.nodes[link.node_a].body.position
        b = sim.vehicle.nodes[link.node_b].body.position
        assert abs((b - a).length - link.rest_length) / link.rest_length < 0.02


def test_weak_beams_break_and_disconnect_core() -> None:
    weak = replace(DEFAULT_CATALOG, joints=replace(DEFAULT_CATALOG.joints, beam_n=20.0))
    sim = make_sim(make_buggy(), catalog=weak)
    sim.vehicle.set_throttle(1.0)
    sim.run(2.0)
    assert sim.vehicle.broken_links
    assert all(lk.broken for lk in sim.vehicle.links.values())
    assert not sim.vehicle.core_has_drive()
    assert all(w.motor is None for w in sim.vehicle.wheels.values())


def test_battery_runs_out_and_motors_go_limp() -> None:
    sim = make_sim(make_buggy(), battery_j=500.0)
    sim.vehicle.set_throttle(1.0)
    sim.run(4.0)
    assert sim.vehicle.energy_j == 0.0
    assert sim.vehicle.energy_fraction == 0.0
    assert all(w.motor is None or w.motor.max_force == 0.0 for w in sim.vehicle.wheels.values())


def test_motor_rehomes_when_reaction_beam_breaks() -> None:
    sim = make_sim(make_buggy())
    vehicle = sim.vehicle
    wheel = next(iter(vehicle.wheels.values()))
    assert wheel.motor is not None
    original_ref = wheel.motor.a
    link = next(lk for lk in vehicle.links.values() if lk.body is original_ref)
    vehicle._break(link)
    vehicle._rehome_motors()
    assert wheel.motor is not None
    assert wheel.motor.a is not original_ref
    assert wheel.motor in sim.world.space.constraints


def test_spring_suspension_compresses_under_load() -> None:
    design = make_buggy(motors=False)
    rear_wheel = design.wheels[0]
    top = design.nodes[2]
    # replace the rear diagonal beam with a spring
    beam = next(lk for lk in design.links if lk.joins(rear_wheel.node, top.id))
    design.remove_link(beam.id)
    design.connect(rear_wheel.node, top.id, LinkKind.SPRING)
    for n in design.nodes:
        if n.is_core:
            n.ballast = 5
    sim = make_sim(design)
    sim.run(2.0)
    spring = next(lk for lk in sim.vehicle.links.values() if lk.kind is LinkKind.SPRING)
    a = sim.vehicle.nodes[spring.node_a].body.position
    b = sim.vehicle.nodes[spring.node_b].body.position
    assert (b - a).length < spring.rest_length
    assert not spring.broken


def test_rolling_resistance_stops_a_coasting_vehicle() -> None:
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(1.0)
    sim.run(3.0)
    sim.vehicle.set_throttle(0.0)
    sim.run(30.0)
    vx, _ = sim.vehicle.velocity
    assert abs(vx) < 0.05
    for w in sim.vehicle.wheels.values():
        assert abs(w.body.angular_velocity) < 0.2


def test_weak_axle_breaks_and_the_wheel_comes_off() -> None:
    weak = replace(DEFAULT_CATALOG, joints=replace(DEFAULT_CATALOG.joints, axle_n=50.0))
    sim = make_sim(make_buggy(), catalog=weak)
    sim.run(1.0)
    vehicle = sim.vehicle
    assert len(vehicle.detached_wheels) == 2
    assert vehicle.broken_count == 2
    assert all(w.detached and w.motor is None for w in vehicle.wheels.values())
    assert not any(w.axle in sim.world.space.constraints for w in vehicle.wheels.values())
    assert not vehicle.core_has_drive()


def test_small_drop_is_survived() -> None:
    sim = make_sim(make_buggy(), drop_height=1.0)
    sim.run(2.0)
    assert sim.vehicle.broken_count == 0
    assert max(lk.stress for lk in sim.vehicle.links.values()) < 1.0


def test_hard_landing_breaks_joints() -> None:
    sim = make_sim(make_buggy(), drop_height=8.0)
    sim.run(3.0)
    assert sim.vehicle.broken_count >= 1


def _tyre_sag(sim: Sim) -> list[float]:
    """How far each node sits below its wheel's centre, as a share of the radius."""
    v = sim.vehicle
    return [
        (w.body.position.y - v.nodes[w.node_id].body.position.y) / w.shape.radius
        for w in v.wheels.values()
    ]


def test_tyres_sag_under_the_vehicle_weight() -> None:
    sim = make_sim(make_buggy())
    sim.run(3.0)
    sag = DEFAULT_CATALOG.tyre.sag
    assert all(0.5 * sag < s < 1.5 * sag for s in _tyre_sag(sim))


def test_tyres_are_sized_to_the_vehicle_weight() -> None:
    design = make_buggy()
    for node in design.nodes:
        if not node.is_core:
            node.ballast = 2
    sim = make_sim(design)
    sim.run(3.0)
    sag = DEFAULT_CATALOG.tyre.sag
    assert all(0.5 * sag < s < 1.5 * sag for s in _tyre_sag(sim))


def _landing(tyre: TyreSpec) -> tuple[float, float]:
    """Deepest tyre squash (share of radius) and fastest rebound (m/s) after a 1.5 m drop."""
    sim = make_sim(make_buggy(), drop_height=1.5, catalog=replace(DEFAULT_CATALOG, tyre=tyre))
    dt = sim.world.dt
    while sim.vehicle.velocity[1] > -1.0:
        sim.run(dt)
    while sim.vehicle.velocity[1] < 0.0:
        sim.run(dt)  # until the landing has stopped the fall
    squash = max(_tyre_sag(sim))
    rebound = 0.0
    for _ in range(round(1.5 / dt)):
        sim.run(dt)
        squash = max(squash, *_tyre_sag(sim))
        rebound = max(rebound, sim.vehicle.velocity[1])
    return squash, rebound


def test_tyres_soak_up_a_landing() -> None:
    tyre = DEFAULT_CATALOG.tyre
    squash, rebound = _landing(tyre)
    _, rigid_rebound = _landing(replace(tyre, travel=0.0))
    assert squash > tyre.sag
    assert rebound < 0.5 * rigid_rebound


def test_joint_strength_scale_multiplies_every_limit() -> None:
    joints = replace(DEFAULT_CATALOG.joints, scale=2.0)
    assert joints.beam == 2 * joints.beam_n
    assert joints.spring == 2 * joints.spring_n
    assert joints.axle == 2 * joints.axle_n
    tough = replace(DEFAULT_CATALOG, joints=joints)
    sim = make_sim(make_buggy(), catalog=tough, drop_height=8.0)
    sim.run(3.0)
    assert sim.vehicle.broken_count == 0
