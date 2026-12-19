"""The build panel's battery line and the Battery pack tool."""

from tests.factories import make_buggy
from tests.unit.game.test_editor import click
from torque.config import GameRules
from torque.domain.design import VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG, WheelSize
from torque.game.editor import RIGHT, BuildEditor, Tool
from torque.game.scenes.build_scene import battery_row

RULES = GameRules()


def test_the_built_in_battery_line() -> None:
    row = battery_row(make_buggy(motors=False), DEFAULT_CATALOG, RULES)
    assert row == [("Battery", f"300 kJ, under {RULES.battery_range_m:.0f} m")]


def test_motors_shorten_the_reach() -> None:
    def reach(design: VehicleDesign) -> int:
        ((_label, text),) = battery_row(design, DEFAULT_CATALOG, RULES)
        return int(text.split("under ")[1].removesuffix(" m"))

    free = reach(make_buggy(motors=False))
    driven = make_buggy()
    medium = reach(driven)
    for w in driven.wheels:
        w.size = WheelSize.LARGE
    assert reach(driven) < medium < free


def test_the_battery_tool_adds_and_removes_packs() -> None:
    ed = BuildEditor(make_buggy(), RULES)
    node = next(n for n in ed.design.nodes if not n.is_core)
    ed.tool = Tool.BATTERY
    click(ed, node.x, node.y)
    click(ed, node.x, node.y)
    assert node.batteries == 2
    click(ed, node.x, node.y, RIGHT)
    assert node.batteries == 1
    ((_label, text),) = battery_row(ed.design, DEFAULT_CATALOG, RULES)
    assert text.startswith("450 kJ")
    click(ed, 3.5, 3.5)
    assert ed.message is not None
