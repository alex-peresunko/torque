"""Physics of the creative parts: thrusters, wings, ropes, pistons, skids, hinges, sizes."""

import math

import pytest

from tests.factories import make_buggy
from tests.integration.sim import make_sim
from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, WheelSize


def _sled(kind: LinkKind = LinkKind.SKID) -> tuple[VehicleDesign, int, int, int]:
    """A flat plate with the core riding on it, no wheels."""
    d = VehicleDesign(name="sled")
    a, b = d.add_node(-1.0, 0.1), d.add_node(1.0, 0.1)
    core = d.add_node(0.0, 0.45, is_core=True)
    base = d.connect(a.id, b.id, kind)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    return d, a.id, b.id, base.id


def test_thruster_pushes_toward_its_node_and_drains_battery() -> None:
    design, a, b, base = _sled()
    design.add_thruster(base, b)
    sim = make_sim(design)
    sim.vehicle.set_thrust(True)
    sim.run(1.0)
    assert sim.vehicle.position[0] > 2.0
    used = sim.vehicle.battery_capacity_j - sim.vehicle.energy_j
    assert used == pytest.approx(DEFAULT_CATALOG.thruster.power_w * 1.0, rel=0.02)

    design.add_thruster(base, a)  # point the other way
    sim = make_sim(design)
    sim.vehicle.set_thrust(True)
    sim.run(1.0)
    assert sim.vehicle.position[0] < -2.0


def test_thruster_idles_without_the_key() -> None:
    design, _, b, base = _sled()
    design.add_thruster(base, b)
    sim = make_sim(design)
    sim.run(1.0)
    assert abs(sim.vehicle.position[0]) < 0.1
    assert sim.vehicle.energy_j == sim.vehicle.battery_capacity_j


def test_skid_plate_is_slippery_and_covers_its_nodes() -> None:
    sim = make_sim(_sled(LinkKind.SKID)[0])
    sim.run(0.5)
    skid = next(lk for lk in sim.vehicle.links.values() if lk.kind is LinkKind.SKID)
    beam = next(lk for lk in sim.vehicle.links.values() if lk.kind is LinkKind.BEAM)
    assert skid.shape is not None and beam.shape is not None
    assert skid.shape.friction < beam.shape.friction / 3
    node_r = max(sim.vehicle.nodes[n].shape.radius for n in (skid.node_a, skid.node_b))
    assert skid.shape.radius > node_r  # the plate, not the nodes, meets the ground
    assert skid.break_force > beam.break_force


def test_wing_slows_a_fall_compared_with_a_beam() -> None:
    def fall(kind: LinkKind) -> float:
        d = VehicleDesign(name="canopy")
        left, right = d.add_node(-1.25, 0.8), d.add_node(1.25, 0.8)
        core = d.add_node(0.0, 0.0, is_core=True)
        d.connect(left.id, right.id, kind)
        d.connect(left.id, core.id, LinkKind.BEAM)
        d.connect(right.id, core.id, LinkKind.BEAM)
        sim = make_sim(d, drop_height=14.0)  # below the thin air
        sim.run(1.5)
        return sim.vehicle.core.body.velocity.y

    beam, wing = fall(LinkKind.BEAM), fall(LinkKind.WING)
    assert beam < -12.5  # almost free fall: only air drag slows it
    assert wing > -6.0


def test_wing_glides_forward_when_tilted() -> None:
    d = VehicleDesign(name="glider")
    core = d.add_node(0.0, 0.0, is_core=True)
    tip = d.add_node(2.5, -0.8)  # nose down to the right
    d.connect(core.id, tip.id, LinkKind.WING)
    sim = make_sim(d, drop_height=14.0)  # below the thin air
    sim.run(1.5)
    assert sim.vehicle.core.body.velocity.x > 1.0


def test_rope_holds_length_and_goes_slack() -> None:
    d = VehicleDesign(name="pendulum")
    core = d.add_node(0.0, 2.0, is_core=True)
    weight = d.add_node(1.5, 2.0)
    d.connect(core.id, weight.id, LinkKind.ROPE)
    sim = make_sim(d, drop_height=3.0)
    sim.vehicle.core.body.body_type = sim.vehicle.core.body.STATIC
    rope = next(iter(sim.vehicle.links.values()))
    a = sim.vehicle.nodes[rope.node_a].body
    b = sim.vehicle.nodes[rope.node_b].body
    lowest = b.position.y
    for _ in range(120):
        sim.run(1 / 120)
        assert (b.position - a.position).length <= rope.rest_length + 0.02
        lowest = min(lowest, b.position.y)
    assert lowest < a.position.y - 1.3  # swung down under the anchor


def test_piston_extends_when_toggled_and_returns() -> None:
    d = VehicleDesign(name="jack")
    base = d.add_node(0.0, 0.5)
    core = d.add_node(0.0, 1.5, is_core=True)
    left, right = d.add_node(-1.0, 0.5), d.add_node(1.0, 0.5)
    d.connect(left.id, right.id, LinkKind.BEAM)
    d.connect(left.id, base.id, LinkKind.BEAM)
    pis = d.connect(base.id, core.id, LinkKind.PISTON)
    d.connect(left.id, core.id, LinkKind.ROPE)
    d.connect(right.id, core.id, LinkKind.ROPE)
    sim = make_sim(d)
    link = sim.vehicle.links[pis.id]

    def length() -> float:
        a = sim.vehicle.nodes[link.node_a].body.position
        b = sim.vehicle.nodes[link.node_b].body.position
        return (b - a).length

    sim.run(0.5)
    assert length() == pytest.approx(1.0, abs=0.03)
    assert sim.vehicle.toggle_actuators()
    sim.run(1.5)
    assert length() == pytest.approx(1.5, abs=0.05)
    sim.vehicle.toggle_actuators()
    sim.run(1.5)
    assert length() == pytest.approx(1.0, abs=0.05)
    assert not link.broken


def test_hinge_swings_by_its_angle_in_the_right_direction() -> None:
    def swung(swing_sign: int) -> float:
        d = VehicleDesign(name="arm")
        left, mid = d.add_node(-1.0, 0.2), d.add_node(0.0, 0.2, is_core=True)
        right = d.add_node(1.0, 0.2)
        tip = d.add_node(0.0, 1.2)
        d.connect(left.id, right.id, LinkKind.BEAM)
        base = d.connect(left.id, mid.id, LinkKind.BEAM)
        arm = d.connect(mid.id, tip.id, LinkKind.BEAM)
        d.connect(mid.id, right.id, LinkKind.BEAM)
        h = d.add_hinge(mid.id, base.id, arm.id)
        if swing_sign < 0:
            d.flip_hinge(h.id)
        sim = make_sim(d)
        sim.run(0.5)
        sim.vehicle.toggle_actuators()
        sim.run(2.0)
        hinge = next(iter(sim.vehicle.hinges.values()))
        return math.degrees(hinge.relative_angle() - hinge.rest_angle)

    assert swung(+1) == pytest.approx(90.0, abs=8.0)
    assert swung(-1) == pytest.approx(-90.0, abs=8.0)


def test_hinge_holds_a_cantilever_when_off() -> None:
    d = VehicleDesign(name="flag")
    left, mid = d.add_node(-1.0, 0.2), d.add_node(0.0, 0.2, is_core=True)
    right, tip = d.add_node(1.0, 0.2), d.add_node(0.0, 1.5)
    d.connect(left.id, right.id, LinkKind.BEAM)
    base = d.connect(left.id, mid.id, LinkKind.BEAM)
    d.connect(mid.id, right.id, LinkKind.BEAM)
    pole = d.connect(mid.id, tip.id, LinkKind.BEAM)
    d.add_hinge(mid.id, base.id, pole.id)
    sim = make_sim(d)
    sim.run(2.0)
    assert sim.vehicle.nodes[tip.id].body.position.y > 1.4


def test_broken_link_disables_its_hinge() -> None:
    d = make_buggy()
    lk1, lk2 = d.links_of(d.wheels[0].node)[:2]
    shared = d.wheels[0].node
    d.add_hinge(shared, lk1.id, lk2.id)
    sim = make_sim(d)
    sim.vehicle._break(sim.vehicle.links[lk1.id])
    hinge = next(iter(sim.vehicle.hinges.values()))
    assert not hinge.active
    sim.run(0.2)


def test_big_wheels_drive_faster_small_wheels_climb_less() -> None:
    def top_speed(size: WheelSize) -> float:
        d = make_buggy()
        for w in d.wheels:
            w.size = size
        sim = make_sim(d)
        sim.vehicle.set_throttle(1.0)
        sim.run(6.0)
        return sim.vehicle.velocity[0]

    assert top_speed(WheelSize.LARGE) > top_speed(WheelSize.MEDIUM) > top_speed(WheelSize.SMALL)


def test_large_wheel_radius_reaches_physics() -> None:
    d = VehicleDesign()
    core = d.add_node(0, 1.5, is_core=True)
    hub = d.add_node(0, 0.7)
    d.connect(core.id, hub.id, LinkKind.BEAM)
    d.attach_wheel(hub.id, WheelKind.FREE, WheelSize.LARGE)
    sim = make_sim(d)
    assert next(iter(sim.vehicle.wheels.values())).shape.radius == pytest.approx(0.7)


def test_actuators_report_motion_until_they_arrive() -> None:
    d = VehicleDesign(name="jack")
    base = d.add_node(0.0, 0.5)
    core = d.add_node(0.0, 1.5, is_core=True)
    left, right = d.add_node(-1.0, 0.5), d.add_node(1.0, 0.5)
    d.connect(left.id, right.id, LinkKind.BEAM)
    d.connect(left.id, base.id, LinkKind.BEAM)
    d.connect(base.id, core.id, LinkKind.PISTON)
    d.connect(left.id, core.id, LinkKind.ROPE)
    d.connect(right.id, core.id, LinkKind.ROPE)
    sim = make_sim(d)
    sim.run(0.5)
    assert not sim.vehicle.actuators_moving()
    sim.vehicle.toggle_actuators()
    sim.run(0.1)
    assert sim.vehicle.actuators_moving()
    sim.run(1.5)
    assert not sim.vehicle.actuators_moving()
