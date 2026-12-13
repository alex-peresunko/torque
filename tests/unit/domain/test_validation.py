from dataclasses import replace

from tests.factories import make_buggy
from torque.config import GameRules
from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.validation import IssueCode, Severity, has_errors, validate

RULES = GameRules()


def codes(design: VehicleDesign, rules: GameRules = RULES) -> set[IssueCode]:
    return {i.code for i in validate(design, rules)}


def test_buggy_is_valid() -> None:
    issues = validate(make_buggy(), RULES)
    assert not has_errors(issues), issues


def test_missing_core() -> None:
    d = VehicleDesign()
    d.add_node(0, 1)
    assert IssueCode.NO_CORE in codes(d)


def test_over_budget() -> None:
    assert IssueCode.OVER_BUDGET in codes(make_buggy(), replace(RULES, budget=50))


def test_disconnected_part_reported_with_node_ids() -> None:
    d = make_buggy()
    stray = d.add_node(3.0, 3.0)
    issue = next(i for i in validate(d, RULES) if i.code is IssueCode.DISCONNECTED)
    assert issue.node_ids == (stray.id,)


def test_out_of_build_area() -> None:
    d = make_buggy()
    d.move_node(d.nodes[0].id, 10.0, 0.5)
    assert IssueCode.OUT_OF_BUILD_AREA in codes(d)


def test_link_length_limits() -> None:
    d = VehicleDesign()
    core = d.add_node(0, 1, is_core=True)
    close = d.add_node(0.1, 1)
    d.connect(core.id, close.id, LinkKind.BEAM)
    far = d.add_node(-4, 3.9)
    far2 = d.add_node(4, 0)
    d.connect(far.id, far2.id, LinkKind.SPRING)
    found = codes(d)
    assert IssueCode.LINK_TOO_SHORT in found
    assert IssueCode.LINK_TOO_LONG in found


def test_motor_needs_beam_on_node() -> None:
    d = VehicleDesign()
    core = d.add_node(0, 1.5, is_core=True)
    hub = d.add_node(0, 0.5)
    d.connect(core.id, hub.id, LinkKind.SPRING)
    d.attach_wheel(hub.id, WheelKind.MOTOR)
    assert IssueCode.MOTOR_WITHOUT_BEAM in codes(d)


def test_no_motor_is_only_a_warning() -> None:
    issues = validate(make_buggy(motors=False), RULES)
    no_motor = [i for i in issues if i.code is IssueCode.NO_MOTOR]
    assert no_motor and no_motor[0].severity is Severity.WARNING
    assert not has_errors(issues)
