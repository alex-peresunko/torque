"""Gameplay validation of a design. It returns issues for the build UI to show.

A design with any ``ERROR`` issue cannot be run. ``WARNING`` issues are only advisory.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum

from torque.config import GameRules
from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import DEFAULT_CATALOG, Catalog


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class IssueCode(StrEnum):
    NO_CORE = "no_core"
    OVER_BUDGET = "over_budget"
    DISCONNECTED = "disconnected"
    LINK_TOO_SHORT = "link_too_short"
    LINK_TOO_LONG = "link_too_long"
    OUT_OF_BUILD_AREA = "out_of_build_area"
    MOTOR_WITHOUT_BEAM = "motor_without_beam"
    NO_MOTOR = "no_motor"


@dataclass(frozen=True, slots=True)
class Issue:
    code: IssueCode
    message: str
    severity: Severity = Severity.ERROR
    node_ids: tuple[int, ...] = field(default_factory=tuple)
    link_ids: tuple[int, ...] = field(default_factory=tuple)


def validate(
    design: VehicleDesign, rules: GameRules, catalog: Catalog = DEFAULT_CATALOG
) -> list[Issue]:
    issues: list[Issue] = []
    core = design.core()
    if core is None:
        issues.append(Issue(IssueCode.NO_CORE, "Place a core (driver) node."))

    cost = design.cost(catalog)
    if cost > rules.budget:
        issues.append(Issue(IssueCode.OVER_BUDGET, f"Over budget: {cost} / {rules.budget}."))

    outside = tuple(n.id for n in design.nodes if not rules.build_area.contains(n.x, n.y))
    if outside:
        issues.append(
            Issue(IssueCode.OUT_OF_BUILD_AREA, "Nodes outside the build area.", node_ids=outside)
        )

    issues.extend(_check_link_lengths(design, catalog))

    if core is not None:
        reachable = _reachable_from(design, core.id)
        unreachable = tuple(n.id for n in design.nodes if n.id not in reachable)
        if unreachable:
            issues.append(
                Issue(
                    IssueCode.DISCONNECTED,
                    "Some parts are not connected to the core.",
                    node_ids=unreachable,
                )
            )

    motors = [w for w in design.wheels if w.kind is WheelKind.MOTOR]
    unbraced = tuple(
        w.node
        for w in motors
        if not any(lk.kind is LinkKind.BEAM for lk in design.links_of(w.node))
    )
    if unbraced:
        issues.append(
            Issue(
                IssueCode.MOTOR_WITHOUT_BEAM,
                "A motor wheel needs a beam on its node to push against.",
                node_ids=unbraced,
            )
        )
    if not motors:
        issues.append(
            Issue(IssueCode.NO_MOTOR, "No motor wheels: it won't move.", Severity.WARNING)
        )
    return issues


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity is Severity.ERROR for i in issues)


def _check_link_lengths(design: VehicleDesign, catalog: Catalog) -> list[Issue]:
    short: list[int] = []
    long: list[int] = []
    for lk in design.links:
        spec_min, spec_max = (
            (catalog.beam.min_length, catalog.beam.max_length)
            if lk.kind is LinkKind.BEAM
            else (catalog.spring.min_length, catalog.spring.max_length)
        )
        length = design.link_length(lk)
        if length < spec_min:
            short.append(lk.id)
        elif length > spec_max:
            long.append(lk.id)
    issues: list[Issue] = []
    if short:
        issues.append(Issue(IssueCode.LINK_TOO_SHORT, "Links too short.", link_ids=tuple(short)))
    if long:
        issues.append(Issue(IssueCode.LINK_TOO_LONG, "Links too long.", link_ids=tuple(long)))
    return issues


def _reachable_from(design: VehicleDesign, start: int) -> set[int]:
    seen = {start}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for lk in design.links_of(current):
            nxt = lk.other(current)
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen
