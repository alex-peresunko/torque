"""Bungee cords, balloons and gyros in the design model."""

import json

import pytest
from pydantic import ValidationError

from tests.factories import make_buggy
from torque.domain.design import DesignError, LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG


def test_bungee_is_a_soft_link_priced_per_metre() -> None:
    assert not LinkKind.BUNGEE.is_rigid
    d = VehicleDesign()
    a, b = d.add_node(0, 1, is_core=True), d.add_node(2, 1)
    d.connect(a.id, b.id, LinkKind.BUNGEE)
    assert d.cost() == DEFAULT_CATALOG.node.cost + 8  # 2 m * 4
    spec = DEFAULT_CATALOG.bungee
    assert spec.stiffness_for(2.0) == pytest.approx(spec.stiffness_for(1.0) / 2)


def test_balloon_ties_to_a_node_once_and_counts_in_cost_and_mass() -> None:
    d = make_buggy()
    cost, mass = d.cost(), d.mass()
    node = d.nodes[0]
    balloon = d.add_balloon(node.id)
    assert d.balloon_on(node.id) is balloon
    with pytest.raises(DesignError):
        d.add_balloon(node.id)
    assert d.cost() == cost + DEFAULT_CATALOG.balloon.cost
    assert d.mass() == pytest.approx(mass + DEFAULT_CATALOG.balloon.mass)
    d.remove_node(node.id)
    assert not d.balloons


def test_gyro_needs_a_rigid_link_and_goes_with_it() -> None:
    d = VehicleDesign()
    a, b, c = d.add_node(0, 1, is_core=True), d.add_node(2, 1), d.add_node(1, 2)
    beam = d.connect(a.id, b.id, LinkKind.BEAM)
    cord = d.connect(a.id, c.id, LinkKind.BUNGEE)
    with pytest.raises(DesignError):
        d.add_gyro(cord.id)
    cost = d.cost()
    gyro = d.add_gyro(beam.id)
    assert d.gyro_on(beam.id) is gyro
    with pytest.raises(DesignError):
        d.add_gyro(beam.id)
    assert d.cost() == cost + DEFAULT_CATALOG.gyro.cost
    d.remove_link(beam.id)
    assert not d.gyros


def test_model_rejects_dangling_balloons_and_gyros() -> None:
    raw = json.loads(make_buggy().model_dump_json())
    raw["balloons"] = [{"id": 999, "node": 12345}]
    with pytest.raises(ValidationError):
        VehicleDesign.model_validate(raw)
    raw = json.loads(make_buggy().model_dump_json())
    raw["gyros"] = [{"id": 999, "link": 12345}]
    with pytest.raises(ValidationError):
        VehicleDesign.model_validate(raw)


def test_designs_saved_before_these_parts_still_load() -> None:
    raw = json.loads(make_buggy().model_dump_json())
    del raw["balloons"], raw["gyros"]
    d = VehicleDesign.model_validate(raw)
    assert d.balloons == [] and d.gyros == []


def test_ids_stay_unique() -> None:
    d = make_buggy()
    balloon = d.add_balloon(d.nodes[0].id)
    gyro = d.add_gyro(next(lk for lk in d.links if lk.kind.is_rigid).id)
    ids = [p.id for p in [*d.nodes, *d.links, *d.wheels, *d.balloons, *d.gyros]]
    assert len(ids) == len(set(ids)) and gyro.id == max(ids) and balloon.id < gyro.id
