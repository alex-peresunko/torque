"""Which key does what, and the player's changes to it.

No pygame here: a key is its name in capitals, as printed on it ("W", "SPACE", "["). Every
shortcut the player can change is in :data:`BINDINGS`; the scenes look keys up here and the
key hints on screen are printed from here, so the two always agree.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum

from torque.game.editor import Tool


class Group(Enum):
    """Where a shortcut works. A key may do one thing per screen."""

    RUN = "Run"
    BUILD = "Build"
    BOTH = "Everywhere"
    TOOL = "Tools"

    def overlaps(self, other: Group) -> bool:
        return Group.BOTH in (self, other) or (self is Group.RUN) == (other is Group.RUN)


class Action(StrEnum):
    FORWARD = "run.forward"
    BACKWARD = "run.backward"
    ROCKET = "run.rocket"
    ACTUATE = "run.actuate"
    THROTTLE_MODE = "run.throttle_mode"
    RESTART = "run.restart"
    SPEED = "run.speed"
    SHARE = "run.share"
    SOUND = "sound"
    SNAP = "build.snap"
    PREV_SEED = "build.prev_seed"
    NEXT_SEED = "build.next_seed"
    RANDOM_SEED = "build.random_seed"
    DAILY = "build.daily"
    TAKE_VEHICLE = "build.take_vehicle"
    DROP_CHALLENGE = "build.drop_challenge"


@dataclass(frozen=True, slots=True)
class Binding:
    id: str
    """What the settings file calls it: must never change."""
    group: Group
    label: str
    default: str


def tool_id(tool: Tool) -> str:
    return f"tool.{tool.value}"


BINDINGS = (
    Binding(Action.FORWARD, Group.RUN, "Throttle forward", "D"),
    Binding(Action.BACKWARD, Group.RUN, "Throttle back", "A"),
    Binding(Action.ROCKET, Group.RUN, "Light the next rocket", "SPACE"),
    Binding(Action.ACTUATE, Group.RUN, "Pistons and hinges", "W"),
    Binding(Action.THROTTLE_MODE, Group.RUN, "Auto / manual throttle", "M"),
    Binding(Action.RESTART, Group.RUN, "Restart", "R"),
    Binding(Action.SPEED, Group.RUN, "Fast-forward", "F"),
    Binding(Action.SHARE, Group.RUN, "Share the result", "C"),
    Binding(Action.SOUND, Group.BOTH, "Sound on / off", "V"),
    Binding(Action.SNAP, Group.BUILD, "Grid snap", "G"),
    Binding(Action.PREV_SEED, Group.BUILD, "Previous track", "["),
    Binding(Action.NEXT_SEED, Group.BUILD, "Next track", "]"),
    Binding(Action.RANDOM_SEED, Group.BUILD, "Random track", "R"),
    Binding(Action.DAILY, Group.BUILD, "Daily track", "D"),
    Binding(Action.TAKE_VEHICLE, Group.BUILD, "Take the challenge's vehicle", "I"),
    Binding(Action.DROP_CHALLENGE, Group.BUILD, "Drop the challenge", "X"),
    *(Binding(tool_id(tool), Group.TOOL, tool.label, tool.key) for tool in Tool),
)
_BY_ID = {b.id: b for b in BINDINGS}
_TOOLS = {tool_id(tool): tool for tool in Tool}

_FIXED = frozenset(
    ["ESCAPE", "RETURN", "ENTER", "BACKSPACE", *(f"F{n}" for n in range(1, 13))]
    + [f"{side} {mod}" for side in ("LEFT", "RIGHT") for mod in ("SHIFT", "CTRL", "ALT", "META")]
    + ["CAPS LOCK", "NUMLOCK", "SCROLL LOCK", "ALT GR", ""]
)
"""Keys with a job on every screen, or that only modify others."""
_FIXED_RUN = frozenset(["LEFT", "RIGHT", "B"])
"""The arrows always throttle and B always goes back to build."""
_FIXED_BUILD = frozenset(["SPACE"])


def key_label(key: str) -> str:
    """``key`` as shown on a key cap."""
    return key if len(key) <= 1 else key.title()


class Keymap:
    def __init__(self, changes: Mapping[str, str] | None = None) -> None:
        """``changes`` are the player's own keys by binding id. A set that clashes (a file
        edited by hand, or from another version) is ignored as a whole."""
        self._keys = {b.id: b.default for b in BINDINGS}
        if changes:
            keys = self._keys | {i: k.upper() for i, k in changes.items() if i in _BY_ID}
            if _is_valid(keys):
                self._keys = keys

    @property
    def changes(self) -> dict[str, str]:
        """Only what differs from the defaults, for the settings file."""
        return {i: k for i, k in self._keys.items() if k != _BY_ID[i].default}

    def key(self, binding_id: str) -> str:
        return self._keys[binding_id]

    def label(self, binding_id: str) -> str:
        return key_label(self._keys[binding_id])

    def tool_key(self, tool: Tool) -> str:
        return self.label(tool_id(tool))

    def action_for(self, key: str, screen: Group) -> Action | None:
        """What ``key`` does on the run or build screen, tools aside."""
        for action in Action:
            if self._keys[action] == key and _BY_ID[action].group.overlaps(screen):
                return action
        return None

    def tool_for(self, key: str) -> Tool | None:
        return next((tool for i, tool in _TOOLS.items() if self._keys[i] == key), None)

    def rebind(self, binding_id: str, key: str) -> bool:
        """Give a shortcut a new key. Whatever had that key takes the old one in exchange.
        Returns False, changing nothing, when that cannot work."""
        old = self._keys[binding_id]
        group = _BY_ID[binding_id].group
        keys = {
            i: old if k == key and _BY_ID[i].group.overlaps(group) else k
            for i, k in self._keys.items()
        }
        keys[binding_id] = key
        if not _is_valid(keys):
            return False
        self._keys = keys
        return True

    def reset(self) -> None:
        self._keys = {b.id: b.default for b in BINDINGS}


def _is_valid(keys: Mapping[str, str]) -> bool:
    """No fixed key is taken and no key does two things on one screen."""
    run: set[str] = set(_FIXED | _FIXED_RUN)
    build: set[str] = set(_FIXED | _FIXED_BUILD)
    for binding_id, key in keys.items():
        group = _BY_ID[binding_id].group
        screens = [run] if group is Group.RUN else [build]
        if group is Group.BOTH:
            screens = [run, build]
        for used in screens:
            if key in used:
                return False
            used.add(key)
    return True
