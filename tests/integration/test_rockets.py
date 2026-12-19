"""One-shot rockets: lit one at a time in order, each burns once and is then spent."""

import pytest

from tests.integration.sim import make_sim
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG

ROCKET = DEFAULT_CATALOG.thruster


def _rocket_sled(rockets: int) -> VehicleDesign:
    """A skid plate with the core on it and ``rockets`` beams carrying rockets forward."""
    d = VehicleDesign(name="sled")
    a, b = d.add_node(-1.0, 0.1), d.add_node(1.0, 0.1)
    core = d.add_node(0.0, 0.45, is_core=True)
    base = d.connect(a.id, b.id, LinkKind.SKID)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    d.add_thruster(base.id, b.id)
    for i in range(rockets - 1):
        n = d.add_node(-0.5 + 0.5 * i, 0.9)
        link = d.connect(core.id, n.id, LinkKind.BEAM)
        d.add_thruster(link.id, n.id if i % 2 else core.id)
    return d


def test_a_rocket_burns_once_for_its_burn_time_then_is_spent() -> None:
    sim = make_sim(_rocket_sled(1))
    rocket = next(iter(sim.vehicle.thrusters.values()))
    sim.run(0.5)
    assert not rocket.firing  # nothing burns until lit
    assert sim.vehicle.ignite_next() is rocket
    sim.run(ROCKET.burn_s - 0.1)
    assert rocket.firing and not rocket.spent
    sim.run(0.2)
    assert rocket.spent and not rocket.firing
    assert sim.vehicle.ignite_next() is None  # it can't be lit again
    sim.run(0.5)
    assert not rocket.firing
    assert sim.vehicle.energy_j == sim.vehicle.battery_capacity_j


def test_rockets_light_one_by_one_in_their_numbered_order() -> None:
    design = _rocket_sled(3)
    sim = make_sim(design)
    by_id = sim.vehicle.thrusters
    numbers = [by_id[t.id].number for t in design.thrusters]
    assert numbers == [1, 2, 3]
    lit = [sim.vehicle.ignite_next() for _ in range(3)]
    assert [r.number for r in lit if r is not None] == [1, 2, 3]
    sim.run(0.1)
    assert len(sim.vehicle.rockets_burning) == 3  # pressed fast, they burn together
    assert sim.vehicle.ignite_next() is None


def test_the_next_rocket_waits_for_the_key() -> None:
    sim = make_sim(_rocket_sled(2))
    sim.vehicle.ignite_next()
    sim.run(ROCKET.burn_s + 0.5)
    assert sim.vehicle.rockets_burning == []
    assert [r.number for r in sim.vehicle.rockets_ready()] == [2]


def test_a_rocket_pushes_with_its_force() -> None:
    sim = make_sim(_rocket_sled(1))
    sim.run(0.3)
    sim.vehicle.ignite_next()
    sim.run(0.5)
    mass = sum(b.mass for b in sim.world.space.bodies if b.body_type == b.DYNAMIC)
    gained = sim.vehicle.velocity[0]
    assert gained == pytest.approx(ROCKET.force / mass * 0.5, rel=0.35)  # less friction


def test_flipping_a_rocket_keeps_its_place_in_the_order() -> None:
    design = _rocket_sled(3)
    first = design.thrusters[0]
    link = design.link(first.link)
    design.add_thruster(link.id, link.other(first.toward))
    assert design.thrusters[0].link == link.id
    assert len(design.thrusters) == 3
