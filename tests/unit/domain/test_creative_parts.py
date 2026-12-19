"""Rope, piston, wing, skid, thruster, hinge and wheel sizes in the design model."""

import json

import pytest
from pydantic import ValidationError

from tests.factories import make_buggy
from torque.config import GameRules
from torque.domain.design import (
    DesignError,
    LinkKind,
    VehicleDesign,
    WheelKind,
    wheel_mass,
    wheel_radius,
)
from torque.domain.parts import DEFAULT_CATALOG, WheelSize
from torque.domain.validation import IssueCode, validate


def _pair(kind: LinkKind, length: float = 2.0) -> tuple[VehicleDesign, int, int, int]:
    d = VehicleDesign()
    a, b = d.add_node(0, 1, is_core=True), d.add_node(length, 1)
    lk = d.connect(a.id, b.id, kind)
    return d, a.id, b.id, lk.id


def test_rigid_kinds() -> None:
    rigid = {k for k in LinkKind if k.is_rigid}
    assert rigid == {LinkKind.BEAM, LinkKind.WING, LinkKind.SKID}


@pytest.mark.parametrize(
    ("kind", "cost"),
    [
        (LinkKind.ROPE, 4),  # 2 m * 2
        (LinkKind.PISTON, 60),
        (LinkKind.WING, 30),  # 2 m * 15
        (LinkKind.SKID, 24),  # 2 m * 12
    ],
)
def test_link_cost_per_kind(kind: LinkKind, cost: int) -> None:
    d, *_ = _pair(kind)
    assert d.cost() == DEFAULT_CATALOG.node.cost + cost


def test_link_length_limits_are_per_kind() -> None:
    d, *_ = _pair(LinkKind.ROPE, 4.5)  # fine for a rope, too long for a piston
    assert IssueCode.LINK_TOO_LONG not in {i.code for i in validate(d, GameRules())}
    d, *_ = _pair(LinkKind.PISTON, 4.5)
    assert IssueCode.LINK_TOO_LONG in {i.code for i in validate(d, GameRules())}


def test_wheel_sizes_scale_radius_cost_and_mass() -> None:
    d = VehicleDesign()
    n = d.add_node(0, 0)
    w = d.attach_wheel(n.id, WheelKind.MOTOR, WheelSize.LARGE)
    assert wheel_radius(w) == pytest.approx(0.70)
    assert wheel_mass(w) == pytest.approx(5.0 * 1.9)
    assert d.cost() == 10 + 128  # node + 80 * 1.6


def test_cycle_wheel_size_wraps() -> None:
    d = make_buggy()
    w = d.wheels[0]
    seen = [d.cycle_wheel_size(w.id).size for _ in range(3)]
    assert seen == [WheelSize.LARGE, WheelSize.SMALL, WheelSize.MEDIUM]


def test_old_json_without_new_fields_still_loads() -> None:
    raw = json.loads(make_buggy().model_dump_json())
    for wheel in raw["wheels"]:
        del wheel["size"]
    del raw["thrusters"], raw["hinges"]
    d = VehicleDesign.model_validate(raw)
    assert all(w.size is WheelSize.MEDIUM for w in d.wheels)


def test_thruster_needs_rigid_link_and_an_end() -> None:
    d, a, b, lk = _pair(LinkKind.BEAM)
    t = d.add_thruster(lk, b)
    assert d.thruster_on(lk) == t
    assert d.cost() == 10 + 10 + DEFAULT_CATALOG.thruster.cost
    d.add_thruster(lk, a)  # replaces, keeping its place
    assert len(d.thrusters) == 1 and d.thrusters[0].toward == a
    with pytest.raises(DesignError):
        d.add_thruster(lk, 999)
    rd, _, rb, rope = _pair(LinkKind.ROPE)
    with pytest.raises(DesignError):
        rd.add_thruster(rope, rb)


def test_hinge_joins_two_rigid_links_at_a_node() -> None:
    d = VehicleDesign()
    a, mid, c = d.add_node(0, 1, is_core=True), d.add_node(1, 1), d.add_node(2, 1)
    l1 = d.connect(a.id, mid.id, LinkKind.BEAM)
    l2 = d.connect(mid.id, c.id, LinkKind.WING)
    h = d.add_hinge(mid.id, l1.id, l2.id)
    assert d.hinge_at(mid.id) == h and h.swing_deg == 90
    assert d.flip_hinge(h.id).swing_deg == -90
    with pytest.raises(DesignError):
        d.add_hinge(a.id, l1.id, l2.id)  # l2 does not touch a
    with pytest.raises(DesignError):
        d.add_hinge(mid.id, l1.id, l1.id)
    rope = d.connect(a.id, c.id, LinkKind.ROPE)
    with pytest.raises(DesignError):
        d.add_hinge(a.id, l1.id, rope.id)


def test_removing_links_and_nodes_cascades_attachments() -> None:
    d = VehicleDesign()
    a, mid, c = d.add_node(0, 1, is_core=True), d.add_node(1, 1), d.add_node(2, 1)
    l1 = d.connect(a.id, mid.id, LinkKind.BEAM)
    l2 = d.connect(mid.id, c.id, LinkKind.BEAM)
    d.add_hinge(mid.id, l1.id, l2.id)
    d.add_thruster(l2.id, c.id)
    d.remove_link(l2.id)
    assert not d.hinges and not d.thrusters
    l2 = d.connect(mid.id, c.id, LinkKind.BEAM)
    d.add_hinge(mid.id, l1.id, l2.id)
    d.add_thruster(l1.id, a.id)
    d.remove_node(c.id)
    assert not d.hinges and len(d.thrusters) == 1
    d.remove_node(a.id)
    assert not d.thrusters


def test_model_rejects_inconsistent_attachments() -> None:
    raw = json.loads(make_buggy().model_dump_json())
    spring = {"id": 99, "kind": "spring", "a": raw["links"][0]["a"], "b": raw["links"][0]["b"]}
    raw["links"][0] = spring
    raw["thrusters"] = [{"id": 100, "link": 99, "toward": spring["a"]}]
    with pytest.raises(ValidationError):
        VehicleDesign.model_validate(raw)


def test_motor_may_push_against_any_rigid_link() -> None:
    d = VehicleDesign()
    core = d.add_node(0, 1.5, is_core=True)
    hub = d.add_node(0, 0.5)
    d.connect(core.id, hub.id, LinkKind.SKID)
    d.attach_wheel(hub.id, WheelKind.MOTOR)
    assert IssueCode.MOTOR_WITHOUT_BEAM not in {i.code for i in validate(d, GameRules())}


def test_ids_stay_unique_with_attachments() -> None:
    d = make_buggy()
    lk = d.links[0]
    t = d.add_thruster(lk.id, lk.a)
    ids = [p.id for p in [*d.nodes, *d.links, *d.wheels, *d.thrusters]]
    assert len(ids) == len(set(ids)) and t.id == max(ids)
