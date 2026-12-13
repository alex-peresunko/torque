import pytest
from pydantic import ValidationError

from tests.factories import make_buggy
from torque.domain.design import DesignError, LinkKind, VehicleDesign, WheelKind


def test_ids_are_unique_across_parts() -> None:
    d = make_buggy()
    ids = [n.id for n in d.nodes] + [lk.id for lk in d.links] + [w.id for w in d.wheels]
    assert len(ids) == len(set(ids))


def test_single_core_enforced_when_adding_and_setting() -> None:
    d = VehicleDesign()
    a = d.add_node(0, 0, is_core=True)
    b = d.add_node(1, 0, is_core=True)
    assert d.core() == b
    d.set_core(a.id)
    assert [n.id for n in d.nodes if n.is_core] == [a.id]


def test_connect_rejects_duplicates_and_self_links() -> None:
    d = VehicleDesign()
    a, b = d.add_node(0, 0), d.add_node(1, 0)
    d.connect(a.id, b.id, LinkKind.BEAM)
    with pytest.raises(DesignError):
        d.connect(b.id, a.id, LinkKind.SPRING)
    with pytest.raises(DesignError):
        d.connect(a.id, a.id, LinkKind.BEAM)
    with pytest.raises(DesignError):
        d.connect(a.id, 999, LinkKind.BEAM)


def test_remove_node_cascades_links_and_wheels() -> None:
    d = make_buggy()
    rear = d.wheels[0].node
    d.remove_node(rear)
    assert all(rear not in (lk.a, lk.b) for lk in d.links)
    assert all(w.node != rear for w in d.wheels)


def test_wheel_replaces_existing_and_not_on_core() -> None:
    d = make_buggy()
    node = d.wheels[0].node
    d.attach_wheel(node, WheelKind.FREE)
    assert len([w for w in d.wheels if w.node == node]) == 1
    core = d.core()
    assert core is not None
    with pytest.raises(DesignError):
        d.attach_wheel(core.id, WheelKind.FREE)


def test_set_core_removes_wheel_on_that_node() -> None:
    d = make_buggy()
    node = d.wheels[0].node
    d.set_core(node)
    assert d.wheel_on(node) is None


def test_ballast_clamped() -> None:
    d = VehicleDesign()
    n = d.add_node(0, 0)
    d.change_ballast(n.id, 99)
    assert n.ballast == 5
    d.change_ballast(n.id, -99)
    assert n.ballast == 0


def test_cost_counts_all_parts() -> None:
    d = VehicleDesign()
    a, b = d.add_node(0, 0), d.add_node(2, 0)
    d.connect(a.id, b.id, LinkKind.BEAM)  # 2 m * 5
    d.attach_wheel(a.id, WheelKind.MOTOR)  # 80
    d.change_ballast(b.id, 2)  # 10
    assert d.cost() == 10 + 10 + 10 + 80 + 10


def test_node_at_finds_nearest_within_radius() -> None:
    d = VehicleDesign()
    d.add_node(0, 0)
    near = d.add_node(1, 0)
    assert d.node_at(0.9, 0.0, 0.3) == near
    assert d.node_at(5, 5, 0.3) is None


def test_model_rejects_dangling_references() -> None:
    with pytest.raises(ValidationError):
        VehicleDesign.model_validate(
            {
                "nodes": [{"id": 1, "x": 0, "y": 0}],
                "links": [{"id": 2, "kind": "beam", "a": 1, "b": 9}],
            }
        )


def test_model_rejects_future_schema() -> None:
    with pytest.raises(ValidationError):
        VehicleDesign.model_validate({"schema_version": 999})
