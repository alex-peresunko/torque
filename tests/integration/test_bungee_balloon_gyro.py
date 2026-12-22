"""Physics of bungee cords, balloons and gyros."""

import math

import pytest

from tests.factories import make_buggy
from tests.integration.sim import Sim, make_sim
from torque.config import Config
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG, Catalog, JointStrength
from torque.physics.replay import replay
from torque.physics.session import RunSession
from torque.physics.wind import LIFT_FULL_M

# ---- bungee --------------------------------------------------------------------------------


def _hanging_weight(
    units: int, length: float = 1.0, catalog: Catalog = DEFAULT_CATALOG
) -> tuple[Sim, int]:
    """A tripod with a ballast weight hanging from its top on a bungee cord."""
    d = VehicleDesign(name="hang")
    left, right = d.add_node(-1.5, 0.1), d.add_node(1.5, 0.1)
    top = d.add_node(0.0, 3.5, is_core=True)
    d.connect(left.id, right.id, LinkKind.BEAM)
    d.connect(left.id, top.id, LinkKind.BEAM)
    d.connect(right.id, top.id, LinkKind.BEAM)
    weight = d.add_node(0.0, 3.5 - length)
    cord = d.connect(top.id, weight.id, LinkKind.BUNGEE)
    for _ in range(units):
        d.change_ballast(weight.id, 1)
    return make_sim(d, catalog=catalog), cord.id


def _span(sim: Sim, link_id: int) -> float:
    link = sim.vehicle.links[link_id]
    a = sim.vehicle.nodes[link.node_a].body.position
    b = sim.vehicle.nodes[link.node_b].body.position
    return (a - b).length


def test_bungee_stretches_with_load_and_long_cords_are_softer() -> None:
    stretch: dict[tuple[int, float], float] = {}
    for units, length in ((1, 1.0), (3, 1.0), (3, 2.0)):
        sim, cord = _hanging_weight(units, length)
        sim.run(10.0)  # a bungee is springy: let the bounce die down
        stretch[units, length] = _span(sim, cord) - length
    assert 0.02 < stretch[1, 1.0] < stretch[3, 1.0] < 0.3
    assert stretch[3, 2.0] == pytest.approx(2 * stretch[3, 1.0], rel=0.15)


def test_bungee_goes_slack_when_pushed() -> None:
    d = VehicleDesign(name="slack")
    a, b = d.add_node(-1.0, 0.1), d.add_node(1.0, 0.1)
    core = d.add_node(0.0, 1.0, is_core=True)
    cord = d.connect(a.id, b.id, LinkKind.BUNGEE)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    sim = make_sim(d)
    sim.run(0.5)
    # squeeze the ends together: a bungee pushes back with nothing
    link = sim.vehicle.links[cord.id]
    na, nb = sim.vehicle.nodes[link.node_a].body, sim.vehicle.nodes[link.node_b].body
    na.position, nb.position = (-0.5, na.position.y), (0.5, nb.position.y)
    na.velocity = nb.velocity = (0.0, 0.0)
    sim.vehicle.before_step(sim.world.dt)
    sim.world.step()
    assert link.extra[0].impulse == 0.0


def test_overloaded_bungee_snaps() -> None:
    weak = Catalog(joints=JointStrength(bungee_n=200.0))
    sim, cord = _hanging_weight(5, catalog=weak)
    sim.run(2.0)
    assert sim.vehicle.links[cord].broken
    sim, cord = _hanging_weight(5)
    sim.run(2.0)
    assert not sim.vehicle.links[cord].broken


# ---- balloons ------------------------------------------------------------------------------


def _kite(balloons: int) -> VehicleDesign:
    d = VehicleDesign(name="kite")
    a, b = d.add_node(-0.8, 0.2), d.add_node(0.8, 0.2)
    core = d.add_node(0.0, 0.8, is_core=True)
    d.connect(a.id, b.id, LinkKind.BEAM)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    for node in (a, b, core)[:balloons]:
        d.add_balloon(node.id)
    return d


def test_enough_balloons_lift_a_light_vehicle_and_drag_caps_the_climb() -> None:
    lift = DEFAULT_CATALOG.balloon.lift
    three = make_sim(_kite(3))
    three.run(1.4)
    assert 6.0 < three.vehicle.position[1] < LIFT_FULL_M  # still in thick air
    mass = _kite(3).mass()
    terminal = math.sqrt((3 * lift - mass * 9.81) / (3 * DEFAULT_CATALOG.balloon.drag_k))
    assert three.vehicle.velocity[1] == pytest.approx(terminal, rel=0.25)


def test_balloons_make_a_heavy_buggy_lighter_without_lifting_it() -> None:
    def settle(balloons: int) -> tuple[float, float]:
        d = make_buggy()
        for node in [n for n in d.nodes if not n.is_core][:balloons]:
            d.add_balloon(node.id)
        sim = make_sim(d)
        sim.run(1.5)
        return sim.vehicle.position[1], sum(w.load for w in sim.vehicle.wheels.values())

    height, load = settle(0)
    lifted_height, lifted_load = settle(2)
    assert lifted_height == pytest.approx(height, abs=0.05)  # still on its wheels
    assert lifted_load < load - 150.0


# ---- gyros ---------------------------------------------------------------------------------


def _spin_in_the_air(gyro: bool, battery_j: float = 300_000.0) -> tuple[Sim, int]:
    d = make_buggy()
    rig = next(lk for lk in d.links if lk.kind.is_rigid)
    if gyro:
        d.add_gyro(rig.id)
    sim = make_sim(d, drop_height=20.0, battery_j=battery_j)
    centre = sim.vehicle.core.body.position
    for body in sim.vehicle._bodies():
        r = body.position - centre
        body.angular_velocity = 4.0
        body.velocity = (-4.0 * r.y, 4.0 * r.x)
    return sim, rig.id


def _tilt_deg(sim: Sim, link_id: int) -> float:
    body = sim.vehicle.links[link_id].body
    assert body is not None
    return math.degrees(math.atan2(math.sin(body.angle), math.cos(body.angle)))


def test_gyro_stops_a_spin_and_levels_the_vehicle() -> None:
    free, rig = _spin_in_the_air(gyro=False)
    free.run(1.8)
    assert abs(free.vehicle.links[rig].body.angular_velocity) > 3.0  # type: ignore[union-attr]
    held, rig = _spin_in_the_air(gyro=True)
    held.run(1.8)
    assert abs(_tilt_deg(held, rig)) < 10.0
    assert held.vehicle.energy_j < held.vehicle.battery_capacity_j  # it ran on the battery


def test_gyro_goes_limp_with_an_empty_battery() -> None:
    sim, rig = _spin_in_the_air(gyro=True, battery_j=1.0)
    sim.run(1.4)
    assert abs(sim.vehicle.links[rig].body.angular_velocity) > 3.0  # type: ignore[union-attr]


def test_broken_link_takes_its_gyro_with_it() -> None:
    sim, rig = _spin_in_the_air(gyro=True)
    sim.vehicle._break(sim.vehicle.links[rig])
    gyro = next(iter(sim.vehicle.gyros.values()))
    assert not gyro.active
    sim.run(0.5)  # no stale motor left in the space
    assert gyro.motor not in sim.world.space.constraints


# ---- whole runs ----------------------------------------------------------------------------


def test_a_run_with_the_new_parts_replays_exactly() -> None:
    d = make_buggy()
    rigid = [lk for lk in d.links if lk.kind.is_rigid]
    d.add_gyro(rigid[0].id)
    d.add_balloon(d.nodes[1].id)
    a, b = rigid[1].a, rigid[1].b
    d.remove_link(rigid[1].id)
    d.connect(a, b, LinkKind.BUNGEE)
    cfg = Config()
    session = RunSession(d, 77, cfg)
    for _ in range(20 * 120):
        if session.is_over:
            break
        session.step()
    session.abort()
    session.step()
    assert session.result is not None and session.result.distance_m > 5.0
    assert replay(d, 77, session.inputs, cfg) == session.result
