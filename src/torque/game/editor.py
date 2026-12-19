"""Build-mode editing logic: tools, pointer gestures, snapping and undo.

Pure Python, with no pygame: the Build scene converts mouse events to world coordinates
and forwards them here, so all editing behaviour can be unit-tested headless.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from torque.config import GameRules
from torque.domain.design import DesignError, Link, LinkKind, Node, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog, WheelSize
from torque.domain.validation import Issue, validate

LEFT, RIGHT = 1, 3
_UNDO_LIMIT = 200


class Tool(StrEnum):
    """Build tools, in toolbar order."""

    BEAM = "beam"
    SPRING = "spring"
    ROPE = "rope"
    BUNGEE = "bungee"
    PISTON = "piston"
    WING = "wing"
    SKID = "skid"
    NODE = "node"
    CORE = "core"
    BALLAST = "ballast"
    BATTERY = "battery"
    WHEEL = "wheel"
    MOTOR = "motor_wheel"
    THRUSTER = "thruster"
    HINGE = "hinge"
    BALLOON = "balloon"
    GYRO = "gyro"
    MOVE = "move"
    DELETE = "delete"

    @property
    def label(self) -> str:
        return _INFO[self][0]

    @property
    def short_label(self) -> str:
        return _INFO[self][1]

    @property
    def key(self) -> str:
        """Keyboard shortcut, as printed on the key."""
        return _INFO[self][2]

    @property
    def hint(self) -> str:
        return _INFO[self][3]

    @property
    def link_kind(self) -> LinkKind | None:
        """The kind of link this tool draws, if it is a link tool."""
        return _LINK_TOOLS.get(self)

    @classmethod
    def for_key(cls, key: str) -> Tool | None:
        key = key.upper()
        return next((t for t in cls if t.key == key), None)


_LINK_TOOLS = {
    Tool.BEAM: LinkKind.BEAM,
    Tool.SPRING: LinkKind.SPRING,
    Tool.ROPE: LinkKind.ROPE,
    Tool.BUNGEE: LinkKind.BUNGEE,
    Tool.PISTON: LinkKind.PISTON,
    Tool.WING: LinkKind.WING,
    Tool.SKID: LinkKind.SKID,
}

_INFO: dict[Tool, tuple[str, str, str, str]] = {
    Tool.BEAM: (
        "Beam",
        "Beam",
        "1",
        "Drag from a node to a node (or empty space) to add a rigid beam.",
    ),
    Tool.SPRING: (
        "Spring",
        "Spring",
        "2",
        "Drag between nodes to add a spring / shock absorber.",
    ),
    Tool.ROPE: (
        "Rope",
        "Rope",
        "L",
        "Drag between nodes to add a rope: it holds them at most this far apart "
        "and goes slack when pushed.",
    ),
    Tool.BUNGEE: (
        "Bungee cord",
        "Bungee",
        "E",
        "Drag between nodes to add a bungee: slack when pushed, it stretches up to double "
        "its length and pulls back harder the further it goes.",
    ),
    Tool.PISTON: (
        "Piston",
        "Piston",
        "P",
        "Drag between nodes to add a piston. In a run, W extends every piston "
        "by half its length and back.",
    ),
    Tool.WING: (
        "Wing",
        "Wing",
        "W",
        "Drag between nodes to add a wing: a rigid plate that catches the air. Tilt it to "
        "glide. Long wings lift more but flutter apart sooner, and air too high up holds "
        "no lift.",
    ),
    Tool.SKID: (
        "Skid plate",
        "Skid",
        "K",
        "Drag between nodes to add a skid: a tough, slippery plate that slides over rocks.",
    ),
    Tool.NODE: ("Node", "Node", "3", "Click to place a node."),
    Tool.CORE: (
        "Core",
        "Core",
        "7",
        "Click a node (or empty space) to place the driver core.",
    ),
    Tool.BALLAST: (
        "Ballast",
        "Ballast",
        "6",
        "Left-click a node to add 10 kg, right-click to remove.",
    ),
    Tool.BATTERY: (
        "Battery pack",
        "Battery",
        "A",
        "Click a node to add a pack: +150 kJ of charge, but 20 kg. "
        "Right-click removes one. Up to 2 per node.",
    ),
    Tool.WHEEL: (
        "Wheel",
        "Wheel",
        "4",
        "Click a node to put a free-spinning wheel on it. Click the wheel again "
        "to change its size (S / M / L).",
    ),
    Tool.MOTOR: (
        "Motor wheel",
        "Motor",
        "5",
        "Click a node to put a motor wheel on it (it needs a beam there). Click "
        "again to change its size: big wheels are faster, small ones push harder.",
    ),
    Tool.THRUSTER: (
        "Thruster",
        "Rocket",
        "T",
        "Click a beam, wing or skid near the end it should push toward. Click it "
        "again to flip. Each rocket burns once: Space lights the next one, in the "
        "numbered order you placed them.",
    ),
    Tool.HINGE: (
        "Motor hinge",
        "Hinge",
        "H",
        "Click a node where two beams meet, nearer the arm that should swing. "
        "Click again to flip. W swings it 90° in a run.",
    ),
    Tool.BALLOON: (
        "Balloon",
        "Balloon",
        "B",
        "Click a node to tie a balloon to it: it lifts about 13 kg. Light vehicles "
        "with a few balloons float.",
    ),
    Tool.GYRO: (
        "Gyro",
        "Gyro",
        "O",
        "Click a beam, wing or skid to mount a gyro: it turns the vehicle back to its "
        "build angle, using the battery.",
    ),
    Tool.MOVE: ("Move", "Move", "8", "Drag a node to move it."),
    Tool.DELETE: ("Delete", "Delete", "9", "Click a part to delete it."),
}


@dataclass(frozen=True, slots=True)
class LinkPreview:
    start: tuple[float, float]
    end: tuple[float, float]
    length: float
    valid: bool


class BuildEditor:
    def __init__(
        self,
        design: VehicleDesign,
        rules: GameRules,
        catalog: Catalog = DEFAULT_CATALOG,
        grid_m: float = 0.25,
    ) -> None:
        self.design = design
        self.rules = rules
        self.catalog = catalog
        self.grid_m = grid_m
        self.snap = True
        self.tool = Tool.BEAM
        self.cursor: tuple[float, float] = (0.0, 0.0)
        self.message: str | None = None
        self._undo: list[str] = []
        self._redo: list[str] = []
        self._pending: str | None = None
        self._drag_from: int | None = None
        self._moving: int | None = None
        self._issues_cache: tuple[str, list[Issue]] | None = None

    # ---- queries -------------------------------------------------------------------------

    @property
    def issues(self) -> list[Issue]:
        key = self.design.model_dump_json()
        if self._issues_cache is None or self._issues_cache[0] != key:
            self._issues_cache = (key, validate(self.design, self.rules, self.catalog))
        return self._issues_cache[1]

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def dragging_link(self) -> bool:
        return self._drag_from is not None

    def link_preview(self) -> LinkPreview | None:
        if self._drag_from is None:
            return None
        start = self.design.node(self._drag_from)
        end = self.cursor
        length = math.hypot(end[0] - start.x, end[1] - start.y)
        spec = (self.tool.link_kind or LinkKind.BEAM).spec(self.catalog)
        valid = spec.min_length <= length <= spec.max_length
        return LinkPreview((start.x, start.y), end, length, valid)

    def snap_point(self, x: float, y: float) -> tuple[float, float]:
        if self.snap:
            x = round(x / self.grid_m) * self.grid_m
            y = round(y / self.grid_m) * self.grid_m
        area = self.rules.build_area
        return (min(area.max_x, max(area.min_x, x)), min(area.max_y, max(area.min_y, y)))

    # ---- whole-design operations ---------------------------------------------------------

    def replace_design(self, design: VehicleDesign) -> None:
        self._snapshot()
        self.design = design
        self._cancel_gesture()

    def rename(self, name: str) -> None:
        self._snapshot()
        self.design.name = name

    def undo(self) -> None:
        if not self._undo:
            self.message = "Nothing to undo."
            return
        self._redo.append(self.design.model_dump_json())
        self.design = VehicleDesign.model_validate_json(self._undo.pop())
        self._cancel_gesture()

    def redo(self) -> None:
        if not self._redo:
            self.message = "Nothing to redo."
            return
        self._undo.append(self.design.model_dump_json())
        self.design = VehicleDesign.model_validate_json(self._redo.pop())
        self._cancel_gesture()

    # ---- pointer gestures (world coordinates) --------------------------------------------

    def pointer_down(self, x: float, y: float, button: int, pick_radius: float) -> None:
        self.cursor = (x, y)
        self.message = None
        self._pending = self.design.model_dump_json()
        node = self.design.node_at(x, y, pick_radius)
        try:
            if button == RIGHT:
                if self.tool is Tool.BALLAST and node is not None:
                    self.design.change_ballast(node.id, -1, self.catalog)
                elif self.tool is Tool.BATTERY and node is not None:
                    self.design.change_batteries(node.id, -1, self.catalog)
                else:
                    self._delete_at(x, y, pick_radius)
            elif button == LEFT:
                self._primary_down(node, x, y, pick_radius)
        except DesignError as exc:
            self.message = str(exc)
        if self._drag_from is None and self._moving is None:
            self._finish_edit()

    def pointer_move(self, x: float, y: float) -> None:
        self.cursor = (x, y)
        if self._moving is not None:
            sx, sy = self.snap_point(x, y)
            self.design.move_node(self._moving, sx, sy)

    def pointer_up(self, x: float, y: float, button: int, pick_radius: float) -> None:
        self.cursor = (x, y)
        if button != LEFT:
            return
        if self._drag_from is not None:
            self._finish_link(x, y, pick_radius)
        self._drag_from = None
        self._moving = None
        self._finish_edit()

    # ---- internals -----------------------------------------------------------------------

    def _primary_down(self, node: Node | None, x: float, y: float, pick_radius: float) -> None:
        tool = self.tool
        if tool.link_kind is not None:
            start = node if node is not None else self._add_node(x, y)
            self._drag_from = start.id
        elif tool is Tool.NODE:
            if node is None:
                self._add_node(x, y)
        elif tool in (Tool.WHEEL, Tool.MOTOR):
            if node is None:
                self.message = "Click on a node to attach a wheel."
                return
            self._place_wheel(node, WheelKind.MOTOR if tool is Tool.MOTOR else WheelKind.FREE)
        elif tool is Tool.THRUSTER:
            self._place_thruster(x, y, pick_radius)
        elif tool is Tool.HINGE:
            if node is None:
                self.message = "Click on a node where two beams meet."
                return
            self._place_hinge(node, x, y)
        elif tool is Tool.BALLOON:
            if node is None:
                self.message = "Click on a node to tie a balloon to it."
                return
            self.design.add_balloon(node.id)
        elif tool is Tool.GYRO:
            link = self._link_at(x, y, pick_radius, rigid_only=True)
            if link is None:
                self.message = "Click on a beam, wing or skid to mount a gyro."
                return
            self.design.add_gyro(link.id)
        elif tool is Tool.BALLAST:
            if node is not None:
                self.design.change_ballast(node.id, +1, self.catalog)
        elif tool is Tool.BATTERY:
            if node is None:
                self.message = "Click on a node to bolt a battery pack to it."
                return
            self.design.change_batteries(node.id, +1, self.catalog)
        elif tool is Tool.CORE:
            if node is None:
                node = self._add_node(x, y)
            self.design.set_core(node.id)
        elif tool is Tool.MOVE:
            if node is not None:
                self._moving = node.id
        elif tool is Tool.DELETE:
            self._delete_at(x, y, 0.3)

    def _finish_link(self, x: float, y: float, pick_radius: float) -> None:
        assert self._drag_from is not None
        start = self.design.node(self._drag_from)
        target = self.design.node_at(x, y, pick_radius)
        if target is None:
            sx, sy = self.snap_point(x, y)
            min_len = self.catalog.beam.min_length
            if math.hypot(sx - start.x, sy - start.y) < min_len:
                return  # a click without a real drag: leave the (maybe new) node alone
            target = self._add_node(sx, sy, snap=False)
        if target.id == start.id:
            return
        kind = self.tool.link_kind or LinkKind.BEAM
        try:
            self.design.connect(start.id, target.id, kind)
        except DesignError as exc:
            self.message = str(exc)

    def _place_wheel(self, node: Node, kind: WheelKind) -> None:
        existing = self.design.wheel_on(node.id)
        if existing is not None and existing.kind is kind:
            size = self.design.cycle_wheel_size(existing.id).size
            self.message = f"{size.value.capitalize()} wheel."
            return
        size = existing.size if existing is not None else WheelSize.MEDIUM
        self.design.attach_wheel(node.id, kind, size)

    def _place_thruster(self, x: float, y: float, pick_radius: float) -> None:
        link = self._link_at(x, y, pick_radius, rigid_only=True)
        if link is None:
            self.message = "Click on a beam, wing or skid to mount a thruster."
            return
        existing = self.design.thruster_on(link.id)
        if existing is not None:
            self.design.add_thruster(link.id, link.other(existing.toward))
            return
        a, b = self.design.node(link.a), self.design.node(link.b)
        nearer_a = math.hypot(x - a.x, y - a.y) <= math.hypot(x - b.x, y - b.y)
        self.design.add_thruster(link.id, link.a if nearer_a else link.b)

    def _place_hinge(self, node: Node, x: float, y: float) -> None:
        existing = self.design.hinge_at(node.id)
        if existing is not None:
            self.design.flip_hinge(existing.id)
            self.message = "Hinge direction flipped."
            return
        rigid = self.design.rigid_links_of(node.id)
        if len(rigid) < 2:
            self.message = "A hinge needs two beams (or wings/skids) meeting at the node."
            return

        def pointing(lk: Link) -> float:
            """How well the link's direction from the node matches the click offset."""
            other = self.design.node(lk.other(node.id))
            ux, uy = other.x - node.x, other.y - node.y
            norm = math.hypot(ux, uy) or 1.0
            return ((x - node.x) * ux + (y - node.y) * uy) / norm

        arm = max(rigid, key=pointing)
        base = next(lk for lk in rigid if lk.id != arm.id)
        self.design.add_hinge(node.id, base.id, arm.id)

    def _link_at(
        self, x: float, y: float, pick_radius: float, *, rigid_only: bool = False
    ) -> Link | None:
        best, best_d = None, pick_radius
        for link in self.design.links:
            if rigid_only and not link.kind.is_rigid:
                continue
            a, b = self.design.node(link.a), self.design.node(link.b)
            d = _distance_to_segment((x, y), (a.x, a.y), (b.x, b.y))
            if d <= best_d:
                best, best_d = link, d
        return best

    def _add_node(self, x: float, y: float, *, snap: bool = True) -> Node:
        if snap:
            x, y = self.snap_point(x, y)
        existing = self.design.node_at(x, y, 1e-6)
        return existing if existing is not None else self.design.add_node(x, y)

    def _delete_at(self, x: float, y: float, pick_radius: float) -> None:
        """Delete the outermost part under the cursor: attachments before what they sit on."""
        node = self.design.node_at(x, y, pick_radius)
        if node is not None:
            wheel = self.design.wheel_on(node.id)
            hinge = self.design.hinge_at(node.id)
            balloon = self.design.balloon_on(node.id)
            if balloon is not None:
                self.design.remove_balloon(balloon.id)
            elif wheel is not None:
                self.design.remove_wheel(wheel.id)
            elif hinge is not None:
                self.design.remove_hinge(hinge.id)
            else:
                self.design.remove_node(node.id)
            return
        link = self._link_at(x, y, pick_radius)
        if link is None:
            return
        thruster = self.design.thruster_on(link.id)
        gyro = self.design.gyro_on(link.id)
        if thruster is not None:
            self.design.remove_thruster(thruster.id)
        elif gyro is not None:
            self.design.remove_gyro(gyro.id)
        else:
            self.design.remove_link(link.id)

    def _finish_edit(self) -> None:
        if self._pending is not None and self._pending != self.design.model_dump_json():
            self._push_undo(self._pending)
        self._pending = None

    def _snapshot(self) -> None:
        self._push_undo(self.design.model_dump_json())

    def _push_undo(self, state: str) -> None:
        self._undo.append(state)
        del self._undo[:-_UNDO_LIMIT]
        self._redo.clear()

    def _cancel_gesture(self) -> None:
        self._drag_from = None
        self._moving = None
        self._pending = None


def _distance_to_segment(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length_sq))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))
