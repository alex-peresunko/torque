"""Serialisable vehicle design: nodes connected by links (beams/springs), with wheels on nodes.

A design is pure data plus small editing helpers. It is always referentially
consistent: links and wheels only reference existing nodes. Gameplay rules
(budget, connectivity, ...) are checked separately in :mod:`torque.domain.validation`.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from torque.domain.parts import DEFAULT_CATALOG, Catalog

SCHEMA_VERSION = 1


class LinkKind(StrEnum):
    BEAM = "beam"
    SPRING = "spring"


class WheelKind(StrEnum):
    FREE = "wheel"
    MOTOR = "motor_wheel"


class DesignError(ValueError):
    """Raised by editing helpers on an invalid edit (unknown node, duplicate link, ...)."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class _Part(_Model):
    id: int


class Node(_Part):
    x: float
    y: float
    ballast: int = Field(default=0, ge=0)
    is_core: bool = False


class Link(_Part):
    kind: LinkKind
    a: int
    b: int

    def other(self, node_id: int) -> int:
        return self.b if node_id == self.a else self.a

    def joins(self, a: int, b: int) -> bool:
        return {self.a, self.b} == {a, b}


class Wheel(_Part):
    node: int
    kind: WheelKind


class VehicleDesign(_Model):
    schema_version: int = SCHEMA_VERSION
    name: str = "untitled"
    nodes: list[Node] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    wheels: list[Wheel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        if self.schema_version > SCHEMA_VERSION:
            msg = f"design schema v{self.schema_version} is newer than supported v{SCHEMA_VERSION}"
            raise ValueError(msg)
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids")
        known = set(ids)
        for link in self.links:
            if link.a not in known or link.b not in known:
                raise ValueError(f"link {link.id} references a missing node")
            if link.a == link.b:
                raise ValueError(f"link {link.id} connects a node to itself")
        for wheel in self.wheels:
            if wheel.node not in known:
                raise ValueError(f"wheel {wheel.id} references a missing node")
        return self

    # ---- queries -------------------------------------------------------------------------

    def node(self, node_id: int) -> Node:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise DesignError(f"no node {node_id}")

    def link_length(self, link: Link) -> float:
        a, b = self.node(link.a), self.node(link.b)
        return math.hypot(b.x - a.x, b.y - a.y)

    def links_of(self, node_id: int) -> list[Link]:
        return [lk for lk in self.links if node_id in (lk.a, lk.b)]

    def wheel_on(self, node_id: int) -> Wheel | None:
        return next((w for w in self.wheels if w.node == node_id), None)

    def core(self) -> Node | None:
        return next((n for n in self.nodes if n.is_core), None)

    def node_at(self, x: float, y: float, radius: float) -> Node | None:
        """Nearest node within ``radius`` of (x, y), if any."""
        best: Node | None = None
        best_d = radius
        for n in self.nodes:
            d = math.hypot(n.x - x, n.y - y)
            if d <= best_d:
                best, best_d = n, d
        return best

    def cost(self, catalog: Catalog = DEFAULT_CATALOG) -> int:
        total = 0.0
        for n in self.nodes:
            total += catalog.core.cost if n.is_core else catalog.node.cost
            total += n.ballast * catalog.ballast.cost_per_unit
        for lk in self.links:
            if lk.kind is LinkKind.BEAM:
                total += catalog.beam.cost_per_m * self.link_length(lk)
            else:
                total += catalog.spring.cost
        for w in self.wheels:
            total += catalog.motor_wheel.cost if w.kind is WheelKind.MOTOR else catalog.wheel.cost
        return math.ceil(total)

    def mass(self, catalog: Catalog = DEFAULT_CATALOG) -> float:
        total = 0.0
        for n in self.nodes:
            total += catalog.core.mass if n.is_core else catalog.node.mass
            total += n.ballast * catalog.ballast.mass_per_unit
        for lk in self.links:
            if lk.kind is LinkKind.BEAM:
                total += catalog.beam.mass_per_m * self.link_length(lk)
            else:
                total += catalog.spring.mass
        for w in self.wheels:
            total += catalog.motor_wheel.mass if w.kind is WheelKind.MOTOR else catalog.wheel.mass
        return total

    # ---- editing -------------------------------------------------------------------------

    def _next_id(self) -> int:
        parts: list[_Part] = [*self.nodes, *self.links, *self.wheels]
        ids = [p.id for p in parts]
        return max(ids, default=0) + 1

    def add_node(self, x: float, y: float, *, is_core: bool = False) -> Node:
        if is_core:
            for n in self.nodes:
                n.is_core = False
        node = Node(id=self._next_id(), x=x, y=y, is_core=is_core)
        self.nodes.append(node)
        return node

    def move_node(self, node_id: int, x: float, y: float) -> None:
        n = self.node(node_id)
        n.x, n.y = x, y

    def set_core(self, node_id: int) -> None:
        target = self.node(node_id)
        for n in self.nodes:
            n.is_core = n is target
        if (w := self.wheel_on(node_id)) is not None:
            self.wheels.remove(w)

    def connect(self, a: int, b: int, kind: LinkKind) -> Link:
        for node_id in (a, b):
            self.node(node_id)  # raises DesignError if missing
        if a == b:
            raise DesignError("cannot connect a node to itself")
        if any(lk.joins(a, b) for lk in self.links):
            raise DesignError("nodes are already connected")
        link = Link(id=self._next_id(), kind=kind, a=a, b=b)
        self.links.append(link)
        return link

    def attach_wheel(self, node_id: int, kind: WheelKind) -> Wheel:
        node = self.node(node_id)
        if node.is_core:
            raise DesignError("wheels cannot be attached to the core")
        if (existing := self.wheel_on(node_id)) is not None:
            self.wheels.remove(existing)
        wheel = Wheel(id=self._next_id(), node=node_id, kind=kind)
        self.wheels.append(wheel)
        return wheel

    def change_ballast(self, node_id: int, delta: int, catalog: Catalog = DEFAULT_CATALOG) -> None:
        n = self.node(node_id)
        n.ballast = max(0, min(catalog.ballast.max_units, n.ballast + delta))

    def remove_node(self, node_id: int) -> None:
        """Remove a node and everything attached to it."""
        node = self.node(node_id)
        self.links = [lk for lk in self.links if node_id not in (lk.a, lk.b)]
        self.wheels = [w for w in self.wheels if w.node != node_id]
        self.nodes.remove(node)

    def remove_link(self, link_id: int) -> None:
        self.links = [lk for lk in self.links if lk.id != link_id]

    def remove_wheel(self, wheel_id: int) -> None:
        self.wheels = [w for w in self.wheels if w.id != wheel_id]
