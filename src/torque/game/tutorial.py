"""The first-vehicle tutorial: four short steps that follow what the player builds.

No pygame here. The step comes from the design itself, so building ahead, undoing or
deleting a part always shows the right one.
"""

from __future__ import annotations

from dataclasses import dataclass

from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.game.editor import Tool

Point = tuple[float, float]

CORE_AT: Point = (0.0, 1.5)
WHEELS_AT: tuple[Point, Point] = ((-1.25, 0.5), (1.25, 0.5))


@dataclass(frozen=True, slots=True)
class Step:
    title: str
    text: str
    tool: Tool | None = None
    """The tool the step needs."""
    targets: tuple[Point, ...] = ()
    """Where to do it (design metres). Only suggestions: any similar shape counts."""


LEGS = Step(
    "Give the driver two legs",
    "With the Beam tool (1), drag from the driver to each circle.",
    Tool.BEAM,
    WHEELS_AT,
)
TRIANGLE = Step(
    "Close the triangle",
    "Drag a beam between the two lower nodes. Triangles are what keep a frame stiff.",
    Tool.BEAM,
    WHEELS_AT,
)
WHEELS = Step(
    "Add motor wheels",
    "Pick the Motor tool (5) and click both lower nodes.",
    Tool.MOTOR,
    WHEELS_AT,
)
RUN = Step(
    "Take it for a drive",
    "Press Enter. It drives by itself: watch where it fails, then press Esc to come back.",
)
IMPROVE = Step(
    "Now make it go further",
    "Try springs, bigger wheels (click a wheel again) or a lower driver. "
    "Load (Ctrl+O) has starter vehicles to learn from.",
)
STEPS = (LEGS, TRIANGLE, WHEELS, RUN, IMPROVE)


class Tutorial:
    def __init__(self) -> None:
        self.has_run = False
        """Set once a run has started from the :data:`RUN` step."""

    def step(self, design: VehicleDesign) -> Step:
        if self.has_run:
            return IMPROVE
        core = design.core()
        if core is None:
            return LEGS
        beams = [lk for lk in design.links if lk.kind is LinkKind.BEAM]
        legs = {lk.other(core.id) for lk in beams if core.id in (lk.a, lk.b)}
        if len(legs) < 2:
            return LEGS
        if not any({lk.a, lk.b} <= legs for lk in beams):
            return TRIANGLE
        if sum(w.kind is WheelKind.MOTOR for w in design.wheels) < 2:
            return WHEELS
        return RUN

    def started_run(self, design: VehicleDesign) -> None:
        self.has_run = self.has_run or self.step(design) is RUN
