import pytest

from tests.factories import make_buggy
from torque.config import GameRules
from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import WheelSize
from torque.game.editor import LEFT, RIGHT, BuildEditor, Tool

PICK = 0.2


def click(ed: BuildEditor, x: float, y: float, button: int = LEFT) -> None:
    ed.pointer_down(x, y, button, PICK)
    ed.pointer_up(x, y, button, PICK)


def drag(ed: BuildEditor, start: tuple[float, float], end: tuple[float, float]) -> None:
    ed.pointer_down(*start, LEFT, PICK)
    ed.pointer_move(*end)
    ed.pointer_up(*end, LEFT, PICK)


@pytest.fixture
def ed() -> BuildEditor:
    return BuildEditor(VehicleDesign(), GameRules())


def test_node_tool_snaps_and_clamps(ed: BuildEditor) -> None:
    ed.tool = Tool.NODE
    click(ed, 1.13, 0.9)
    click(ed, 99, 99)
    assert [(n.x, n.y) for n in ed.design.nodes] == [(1.25, 1.0), (4.0, 4.0)]


def test_beam_drag_between_empty_points_creates_nodes_and_beam(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (2, 1))
    assert len(ed.design.nodes) == 2
    assert [lk.kind for lk in ed.design.links] == [LinkKind.BEAM]
    # chain from the existing end node
    drag(ed, (2.05, 1.0), (2, 2))
    assert len(ed.design.nodes) == 3
    assert len(ed.design.links) == 2


def test_link_preview_reports_validity(ed: BuildEditor) -> None:
    ed.tool = Tool.SPRING
    ed.pointer_down(0, 1, LEFT, PICK)
    ed.pointer_move(0.2, 1)
    preview = ed.link_preview()
    assert preview is not None and not preview.valid
    ed.pointer_move(1.5, 1)
    preview = ed.link_preview()
    assert preview is not None and preview.valid
    ed.pointer_up(1.5, 1, LEFT, PICK)
    assert ed.link_preview() is None
    assert ed.design.links[0].kind is LinkKind.SPRING


def test_click_without_drag_makes_only_a_node(ed: BuildEditor) -> None:
    click(ed, 0, 1)
    assert len(ed.design.nodes) == 1
    assert not ed.design.links


def test_duplicate_link_reports_message(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (2, 1))
    drag(ed, (2, 1), (0, 1))
    assert ed.message == "nodes are already connected"
    assert len(ed.design.links) == 1


def test_wheels_core_and_ballast_tools() -> None:
    ed = BuildEditor(make_buggy(motors=False), GameRules())
    rear = ed.design.wheels[0].node
    node = ed.design.node(rear)
    ed.tool = Tool.MOTOR
    click(ed, node.x, node.y)
    assert ed.design.wheel_on(rear) is not None
    assert ed.design.wheel_on(rear).kind is WheelKind.MOTOR  # type: ignore[union-attr]

    core = ed.design.core()
    assert core is not None
    ed.tool = Tool.WHEEL
    click(ed, core.x, core.y)
    assert ed.message == "wheels cannot be attached to the core"

    ed.tool = Tool.BALLAST
    click(ed, core.x, core.y)
    click(ed, core.x, core.y)
    click(ed, core.x, core.y, RIGHT)
    assert core.ballast == 1

    ed.tool = Tool.WHEEL
    click(ed, 3.5, 3.5)
    assert ed.message is not None


def test_core_tool_on_empty_space_adds_core(ed: BuildEditor) -> None:
    ed.tool = Tool.CORE
    click(ed, 0, 2)
    core = ed.design.core()
    assert core is not None and (core.x, core.y) == (0, 2)


def test_move_tool_drags_node(ed: BuildEditor) -> None:
    ed.tool = Tool.NODE
    click(ed, 0, 1)
    ed.tool = Tool.MOVE
    drag(ed, (0, 1), (1.1, 2.1))
    node = ed.design.nodes[0]
    assert (node.x, node.y) == (1.0, 2.0)


def test_delete_removes_wheel_then_node_and_links() -> None:
    ed = BuildEditor(make_buggy(), GameRules())
    rear = ed.design.node(ed.design.wheels[0].node)
    ed.tool = Tool.DELETE
    click(ed, rear.x, rear.y)
    assert ed.design.wheel_on(rear.id) is None
    assert any(n.id == rear.id for n in ed.design.nodes)
    click(ed, rear.x, rear.y, RIGHT)  # right-click deletes too
    assert all(n.id != rear.id for n in ed.design.nodes)
    # click on the middle of the top beam
    links_before = len(ed.design.links)
    click(ed, 0.0, 1.3)
    assert len(ed.design.links) == links_before - 1


def test_undo_redo_round_trip(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (2, 1))
    after_beam = ed.design.model_dump_json()
    ed.tool = Tool.NODE
    click(ed, 3, 3)
    ed.undo()
    assert ed.design.model_dump_json() == after_beam
    ed.redo()
    assert len(ed.design.nodes) == 3
    ed.undo()
    ed.undo()
    assert not ed.design.nodes
    ed.undo()
    assert ed.message == "Nothing to undo."
    ed.redo()
    ed.redo()
    ed.redo()
    assert ed.message == "Nothing to redo."


def test_noop_click_does_not_push_undo(ed: BuildEditor) -> None:
    ed.tool = Tool.BALLAST
    click(ed, 1, 1)
    assert not ed.can_undo


def test_replace_and_rename_are_undoable(ed: BuildEditor) -> None:
    ed.replace_design(make_buggy())
    ed.rename("zoom")
    assert ed.design.name == "zoom"
    ed.undo()
    assert ed.design.name == "buggy"
    ed.undo()
    assert not ed.design.nodes


def test_issues_are_cached_and_refresh_on_change(ed: BuildEditor) -> None:
    first = ed.issues
    assert ed.issues is first
    ed.tool = Tool.CORE
    click(ed, 0, 1)
    assert ed.issues is not first


def test_every_tool_has_a_unique_key() -> None:
    keys = [t.key for t in Tool]
    assert len(keys) == len(set(keys)) == 18
    assert not set(keys) & set("VGRDIX")  # build-scene keys: sound, snap, seeds, challenge
    assert [Tool.for_key(str(i)) for i in range(1, 10)] == [
        Tool.BEAM,
        Tool.SPRING,
        Tool.NODE,
        Tool.WHEEL,
        Tool.MOTOR,
        Tool.BALLAST,
        Tool.CORE,
        Tool.MOVE,
        Tool.DELETE,
    ]
    assert Tool.for_key("w") is Tool.WING


@pytest.mark.parametrize(
    ("tool", "kind"),
    [
        (Tool.ROPE, LinkKind.ROPE),
        (Tool.PISTON, LinkKind.PISTON),
        (Tool.WING, LinkKind.WING),
        (Tool.SKID, LinkKind.SKID),
    ],
)
def test_link_tools_draw_their_kind(ed: BuildEditor, tool: Tool, kind: LinkKind) -> None:
    ed.tool = tool
    drag(ed, (0, 1), (2, 1))
    assert [lk.kind for lk in ed.design.links] == [kind]


def test_wheel_tool_cycles_size_on_same_kind(ed: BuildEditor) -> None:
    ed.design.add_node(0, 1)
    ed.tool = Tool.WHEEL
    click(ed, 0, 1)
    click(ed, 0, 1)
    wheel = ed.design.wheels[0]
    assert wheel.size is WheelSize.LARGE
    ed.tool = Tool.MOTOR
    click(ed, 0, 1)  # swapping the kind keeps the size
    assert ed.design.wheels[0].kind is WheelKind.MOTOR
    assert ed.design.wheels[0].size is WheelSize.LARGE


def test_thruster_points_at_nearer_end_and_flips(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (2, 1))
    a, b = ed.design.nodes
    ed.tool = Tool.THRUSTER
    click(ed, 1.6, 1.0)
    assert ed.design.thrusters[0].toward == b.id
    click(ed, 1.0, 1.05)
    assert ed.design.thrusters[0].toward == a.id
    ed.tool = Tool.DELETE
    click(ed, 1.0, 1.0)  # the thruster goes first, then the beam
    assert not ed.design.thrusters and ed.design.links
    click(ed, 1.0, 1.0)
    assert not ed.design.links


def test_thruster_refuses_springs(ed: BuildEditor) -> None:
    ed.tool = Tool.SPRING
    drag(ed, (0, 1), (2, 1))
    ed.tool = Tool.THRUSTER
    click(ed, 1.0, 1.0)
    assert not ed.design.thrusters and ed.message


def test_hinge_picks_the_arm_toward_the_click_and_flips(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (1, 1))
    drag(ed, (1, 1), (2, 1))
    drag(ed, (1, 1), (1, 2))
    mid = ed.design.node_at(1, 1, 0.01)
    up = ed.design.node_at(1, 2, 0.01)
    assert mid is not None and up is not None
    ed.tool = Tool.HINGE
    click(ed, 1.0, 1.1)  # slightly above the node: the vertical beam swings
    hinge = ed.design.hinges[0]
    assert ed.design.link(hinge.link_b).joins(mid.id, up.id)
    click(ed, 1.0, 1.0)
    assert ed.design.hinges[0].swing_deg == -90
    ed.tool = Tool.DELETE
    click(ed, 1.0, 1.0)
    assert not ed.design.hinges and len(ed.design.nodes) == 4


def test_hinge_needs_two_rigid_links(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (1, 1))
    ed.tool = Tool.HINGE
    click(ed, 1.0, 1.0)
    assert not ed.design.hinges and ed.message


def test_link_preview_uses_the_tool_limits(ed: BuildEditor) -> None:
    ed.tool = Tool.ROPE
    ed.pointer_down(0, 1, LEFT, PICK)
    ed.pointer_move(-4, 1)  # 4 m: too long for a piston, fine for a rope
    preview = ed.link_preview()
    assert preview is not None and preview.valid
    ed.tool = Tool.PISTON
    preview = ed.link_preview()
    assert preview is not None and not preview.valid


def test_bungee_tool_draws_a_bungee(ed: BuildEditor) -> None:
    ed.tool = Tool.BUNGEE
    drag(ed, (0, 1), (2, 1))
    assert [lk.kind for lk in ed.design.links] == [LinkKind.BUNGEE]


def test_balloon_goes_on_a_node_and_is_deleted_before_it(ed: BuildEditor) -> None:
    drag(ed, (0, 1), (2, 1))
    ed.tool = Tool.BALLOON
    click(ed, 3.0, 3.0)  # empty space
    assert not ed.design.balloons and ed.message
    click(ed, 2.0, 1.0)
    click(ed, 2.0, 1.0)  # a second one is refused
    assert len(ed.design.balloons) == 1 and ed.message
    click(ed, 2.0, 1.0, RIGHT)
    assert not ed.design.balloons and len(ed.design.nodes) == 2


def test_gyro_needs_a_rigid_link_and_is_deleted_before_it(ed: BuildEditor) -> None:
    ed.tool = Tool.ROPE
    drag(ed, (0, 2), (2, 2))
    ed.tool = Tool.GYRO
    click(ed, 1.0, 2.0)
    assert not ed.design.gyros and ed.message
    ed.tool = Tool.BEAM
    drag(ed, (0, 1), (2, 1))
    ed.tool = Tool.GYRO
    click(ed, 1.0, 1.0)
    assert len(ed.design.gyros) == 1
    ed.tool = Tool.DELETE
    click(ed, 1.0, 1.0)
    assert not ed.design.gyros and len(ed.design.links) == 2
