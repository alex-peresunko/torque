"""Build-mode editing logic: tools, pointer gestures, snapping and undo.

Pure Python, with no pygame: the Build scene converts mouse events to world coordinates
and forwards them here, so all editing behaviour can be unit-tested headless.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from torque.config import GameRules
from torque.domain.design import DesignError, LinkKind, Node, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.domain.validation import Issue, validate

LEFT, RIGHT = 1, 3
_UNDO_LIMIT = 200


class Tool(StrEnum):
    BEAM = "beam"
    SPRING = "spring"
    NODE = "node"
    WHEEL = "wheel"
    MOTOR = "motor_wheel"
    BALLAST = "ballast"
    CORE = "core"
    MOVE = "move"
    DELETE = "delete"

    @property
    def label(self) -> str:
        return _LABELS[self]

    @property
    def hint(self) -> str:
        return _HINTS[self]


_LABELS = {
    Tool.BEAM: "Beam",
    Tool.SPRING: "Spring",
    Tool.NODE: "Node",
    Tool.WHEEL: "Wheel",
    Tool.MOTOR: "Motor wheel",
    Tool.BALLAST: "Ballast",
    Tool.CORE: "Core",
    Tool.MOVE: "Move",
    Tool.DELETE: "Delete",
}
_HINTS = {
    Tool.BEAM: "Drag from a node to a node (or empty space) to add a rigid beam.",
    Tool.SPRING: "Drag between nodes to add a spring / shock absorber.",
    Tool.NODE: "Click to place a node.",
    Tool.WHEEL: "Click a node to put a free-spinning wheel on it.",
    Tool.MOTOR: "Click a node to put a motor wheel on it. It needs a beam on that node.",
    Tool.BALLAST: "Left-click a node to add 10 kg, right-click to remove.",
    Tool.CORE: "Click a node (or empty space) to place the driver core.",
    Tool.MOVE: "Drag a node to move it.",
    Tool.DELETE: "Click a part to delete it.",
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
        spec = self.catalog.beam if self.tool is Tool.BEAM else self.catalog.spring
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
                else:
                    self._delete_at(x, y, pick_radius)
            elif button == LEFT:
                self._primary_down(node, x, y)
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

    def _primary_down(self, node: Node | None, x: float, y: float) -> None:
        tool = self.tool
        if tool in (Tool.BEAM, Tool.SPRING):
            start = node if node is not None else self._add_node(x, y)
            self._drag_from = start.id
        elif tool is Tool.NODE:
            if node is None:
                self._add_node(x, y)
        elif tool in (Tool.WHEEL, Tool.MOTOR):
            if node is None:
                self.message = "Click on a node to attach a wheel."
                return
            kind = WheelKind.MOTOR if tool is Tool.MOTOR else WheelKind.FREE
            self.design.attach_wheel(node.id, kind)
        elif tool is Tool.BALLAST:
            if node is not None:
                self.design.change_ballast(node.id, +1, self.catalog)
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
        kind = LinkKind.BEAM if self.tool is Tool.BEAM else LinkKind.SPRING
        try:
            self.design.connect(start.id, target.id, kind)
        except DesignError as exc:
            self.message = str(exc)

    def _add_node(self, x: float, y: float, *, snap: bool = True) -> Node:
        if snap:
            x, y = self.snap_point(x, y)
        existing = self.design.node_at(x, y, 1e-6)
        return existing if existing is not None else self.design.add_node(x, y)

    def _delete_at(self, x: float, y: float, pick_radius: float) -> None:
        node = self.design.node_at(x, y, pick_radius)
        if node is not None:
            wheel = self.design.wheel_on(node.id)
            if wheel is not None:
                self.design.remove_wheel(wheel.id)
            else:
                self.design.remove_node(node.id)
            return
        best, best_d = None, pick_radius
        for link in self.design.links:
            a, b = self.design.node(link.a), self.design.node(link.b)
            d = _distance_to_segment((x, y), (a.x, a.y), (b.x, b.y))
            if d <= best_d:
                best, best_d = link, d
        if best is not None:
            self.design.remove_link(best.id)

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
