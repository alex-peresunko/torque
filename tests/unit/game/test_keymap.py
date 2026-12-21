import pytest

from torque.game.editor import Tool
from torque.game.keymap import BINDINGS, Action, Group, Keymap, tool_id


def test_the_defaults_never_clash() -> None:
    # rebinding a key to itself runs the full check over the defaults
    assert Keymap().rebind(Action.SNAP, "G")
    assert len({b.id for b in BINDINGS}) == len(BINDINGS)


def test_a_key_does_its_own_thing_on_each_screen() -> None:
    keymap = Keymap()
    assert keymap.action_for("R", Group.RUN) is Action.RESTART
    assert keymap.action_for("R", Group.BUILD) is Action.RANDOM_SEED
    assert keymap.action_for("V", Group.RUN) is keymap.action_for("V", Group.BUILD) is Action.SOUND
    assert keymap.action_for("G", Group.RUN) is None


def test_taking_a_used_key_swaps_the_two() -> None:
    keymap = Keymap()
    assert keymap.rebind(Action.ROCKET, "F")
    assert keymap.key(Action.SPEED) == "SPACE"
    assert keymap.rebind(tool_id(Tool.BEAM), "G")  # a tool and a build action share a screen
    assert keymap.tool_for("G") is Tool.BEAM
    assert keymap.action_for("1", Group.BUILD) is Action.SNAP


def test_the_same_key_on_the_other_screen_is_left_alone() -> None:
    keymap = Keymap()
    assert keymap.rebind(Action.ACTUATE, "G")
    assert keymap.key(Action.SNAP) == "G"
    assert keymap.changes == {Action.ACTUATE: "G"}


@pytest.mark.parametrize(
    ("action", "key"),
    [
        (Action.ROCKET, "ESCAPE"),
        (Action.ROCKET, "F2"),
        (Action.ROCKET, "LEFT SHIFT"),
        (Action.ROCKET, "B"),  # back to build
        (Action.SNAP, "SPACE"),  # runs the design
        (Action.ROCKET, "V"),  # the swap would put sound on Space, which build uses
        (Action.RESTART, "V"),  # the swap would put sound on R, the random track
    ],
)
def test_keys_that_cannot_work_are_refused(action: Action, key: str) -> None:
    keymap = Keymap()
    assert not keymap.rebind(action, key)
    assert keymap.changes == {}


def test_changes_round_trip_and_bad_ones_are_ignored() -> None:
    keymap = Keymap()
    keymap.rebind(Action.ROCKET, "X")
    assert Keymap(keymap.changes).key(Action.ROCKET) == "X"
    assert Keymap({Action.ROCKET: "x", "gone": "Q"}).changes == {Action.ROCKET: "X"}
    assert Keymap({Action.ROCKET: "M"}).changes == {}  # clashes with the throttle mode
    keymap.reset()
    assert keymap.changes == {}
