"""Battery packs: extra charge on a node, paid for in cost and weight."""

import pytest

from tests.factories import make_buggy
from torque.domain.design import DesignError, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG

PACK = DEFAULT_CATALOG.battery_pack


def test_packs_are_clamped_per_node() -> None:
    d = VehicleDesign()
    n = d.add_node(0, 0)
    d.change_batteries(n.id, 99)
    assert n.batteries == PACK.max_units
    d.change_batteries(n.id, -99)
    assert n.batteries == 0


def test_packs_add_cost_mass_and_capacity() -> None:
    d = make_buggy()
    node = next(n for n in d.nodes if not n.is_core)
    cost, mass = d.cost(), d.mass()
    d.change_batteries(node.id, 2)
    assert d.cost() == cost + 2 * PACK.cost_per_unit
    assert d.mass() == pytest.approx(mass + 2 * PACK.mass_per_unit)
    assert d.battery_capacity(300_000.0) == 300_000.0 + 2 * PACK.capacity_j


def test_packs_and_ballast_do_not_share_a_node() -> None:
    d = VehicleDesign()
    a, b = d.add_node(0, 0), d.add_node(1, 0)
    d.change_ballast(a.id, 1)
    with pytest.raises(DesignError):
        d.change_batteries(a.id, 1)
    d.change_batteries(b.id, 1)
    with pytest.raises(DesignError):
        d.change_ballast(b.id, 1)


def test_packs_stay_off_the_core() -> None:
    d = make_buggy()
    core = d.core()
    assert core is not None
    with pytest.raises(DesignError):
        d.change_batteries(core.id, 1)
    other = next(n for n in d.nodes if not n.is_core)
    d.change_batteries(other.id, 1)
    d.set_core(other.id)
    assert other.batteries == 0
