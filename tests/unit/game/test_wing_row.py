"""The build panel's wing line: how fast the longest wing can fly."""

from tests.factories import make_buggy
from torque.domain.design import LinkKind
from torque.domain.parts import DEFAULT_CATALOG
from torque.game.scenes.build_scene import wing_row


def test_no_wing_line_without_wings() -> None:
    assert wing_row(make_buggy(), DEFAULT_CATALOG) == []


def test_the_longest_wing_sets_the_top_speed() -> None:
    design = make_buggy()
    a = design.add_node(-2.0, 2.0)
    b = design.add_node(0.0, 2.0)
    c = design.add_node(1.0, 2.0)
    design.connect(a.id, b.id, LinkKind.WING)  # 2 m
    design.connect(b.id, c.id, LinkKind.WING)  # 1 m
    top = DEFAULT_CATALOG.wing.top_speed_for(2.0) * 3.6
    assert wing_row(design, DEFAULT_CATALOG) == [("Wing top speed", f"{top:.0f} km/h")]
