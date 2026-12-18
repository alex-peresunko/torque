"""The build panel's weight line: mass minus what the balloons lift."""

from tests.factories import make_buggy
from torque.domain.parts import DEFAULT_CATALOG
from torque.game.scenes.build_scene import weight_row

G = -9.81


def test_no_weight_line_without_balloons() -> None:
    assert weight_row(make_buggy(), DEFAULT_CATALOG, G) == []


def test_balloons_take_their_lift_off_the_weight() -> None:
    design = make_buggy()
    node = next(n for n in design.nodes if not n.is_core)
    design.add_balloon(node.id)
    lifted = DEFAULT_CATALOG.balloon.lift / 9.81
    weight = design.mass(DEFAULT_CATALOG) - lifted
    assert design.lift(DEFAULT_CATALOG) == DEFAULT_CATALOG.balloon.lift
    assert weight_row(design, DEFAULT_CATALOG, G) == [
        ("Weight", f"{weight:.0f} kg (balloons lift {lifted:.0f})")
    ]


def test_a_vehicle_its_balloons_can_carry_floats() -> None:
    design = make_buggy()
    for node in design.nodes:
        design.add_balloon(node.id)
    ((label, value),) = weight_row(design, DEFAULT_CATALOG, G)
    assert label == "Weight"
    assert value.startswith("floats")
