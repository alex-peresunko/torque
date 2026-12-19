"""Serialisable vehicle design: nodes joined by links, with wheels, thrusters, hinges,
balloons and gyros.

A design is pure data plus small editing helpers. It is always referentially
consistent: links, wheels and balloons only reference existing nodes, thrusters and gyros
sit on rigid links and hinges join two rigid links at a node they share. Gameplay rules
(budget, connectivity, ...) are checked separately in :mod:`torque.domain.validation`.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from torque.domain.parts import DEFAULT_CATALOG, Catalog, LinkSpec, WheelSize

SCHEMA_VERSION = 1


class LinkKind(StrEnum):
    BEAM = "beam"
    SPRING = "spring"
    ROPE = "rope"
    PISTON = "piston"
    WING = "wing"
    SKID = "skid"
    BUNGEE = "bungee"

    @property
    def is_rigid(self) -> bool:
        """Rigid links are bodies of their own: they can carry thrusters, hinges and motors."""
        return self in _RIGID

    def spec(self, catalog: Catalog = DEFAULT_CATALOG) -> LinkSpec:
        match self:
            case LinkKind.BEAM:
                return catalog.beam
            case LinkKind.SPRING:
                return catalog.spring
            case LinkKind.ROPE:
                return catalog.rope
            case LinkKind.PISTON:
                return catalog.piston
            case LinkKind.WING:
                return catalog.wing
            case LinkKind.SKID:
                return catalog.skid
            case LinkKind.BUNGEE:
                return catalog.bungee


_RIGID = frozenset({LinkKind.BEAM, LinkKind.WING, LinkKind.SKID})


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
    batteries: int = Field(default=0, ge=0)
    """Battery packs on this node (never together with ballast)."""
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
    size: WheelSize = WheelSize.MEDIUM


class Thruster(_Part):
    link: int
    toward: int
    """Node the thruster pushes toward: one of the link's two ends."""


class Hinge(_Part):
    node: int
    link_a: int
    link_b: int
    swing_deg: float = 90.0
    """Angle the hinge drives ``link_b`` to, relative to ``link_a``, when toggled on."""


class Balloon(_Part):
    node: int


class Gyro(_Part):
    link: int


class VehicleDesign(_Model):
    schema_version: int = SCHEMA_VERSION
    name: str = "untitled"
    nodes: list[Node] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    wheels: list[Wheel] = Field(default_factory=list)
    thrusters: list[Thruster] = Field(default_factory=list)
    hinges: list[Hinge] = Field(default_factory=list)
    balloons: list[Balloon] = Field(default_factory=list)
    gyros: list[Gyro] = Field(default_factory=list)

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
        for balloon in self.balloons:
            if balloon.node not in known:
                raise ValueError(f"balloon {balloon.id} references a missing node")
        links = {lk.id: lk for lk in self.links}
        for g in self.gyros:
            lk = links.get(g.link)
            if lk is None or not lk.kind.is_rigid:
                raise ValueError(f"gyro {g.id} must sit on a rigid link")
        for t in self.thrusters:
            lk = links.get(t.link)
            if lk is None or not lk.kind.is_rigid:
                raise ValueError(f"thruster {t.id} must sit on a rigid link")
            if t.toward not in (lk.a, lk.b):
                raise ValueError(f"thruster {t.id} must point at an end of its link")
        for h in self.hinges:
            ends = [links.get(h.link_a), links.get(h.link_b)]
            if h.link_a == h.link_b or not all(
                lk is not None and lk.kind.is_rigid and h.node in (lk.a, lk.b) for lk in ends
            ):
                raise ValueError(f"hinge {h.id} must join two rigid links at its node")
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

    def link(self, link_id: int) -> Link:
        for lk in self.links:
            if lk.id == link_id:
                return lk
        raise DesignError(f"no link {link_id}")

    def wheel_on(self, node_id: int) -> Wheel | None:
        return next((w for w in self.wheels if w.node == node_id), None)

    def thruster_on(self, link_id: int) -> Thruster | None:
        return next((t for t in self.thrusters if t.link == link_id), None)

    def hinge_at(self, node_id: int) -> Hinge | None:
        return next((h for h in self.hinges if h.node == node_id), None)

    def balloon_on(self, node_id: int) -> Balloon | None:
        return next((b for b in self.balloons if b.node == node_id), None)

    def gyro_on(self, link_id: int) -> Gyro | None:
        return next((g for g in self.gyros if g.link == link_id), None)

    def rigid_links_of(self, node_id: int) -> list[Link]:
        return [lk for lk in self.links_of(node_id) if lk.kind.is_rigid]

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
            total += n.batteries * catalog.battery_pack.cost_per_unit
        for lk in self.links:
            total += lk.kind.spec(catalog).cost_for(self.link_length(lk))
        for w in self.wheels:
            base = catalog.motor_wheel.cost if w.kind is WheelKind.MOTOR else catalog.wheel.cost
            total += base * catalog.wheel_sizes[w.size].cost_scale
        total += len(self.thrusters) * catalog.thruster.cost
        total += len(self.hinges) * catalog.hinge.cost
        total += len(self.balloons) * catalog.balloon.cost
        total += len(self.gyros) * catalog.gyro.cost
        return math.ceil(total)

    def mass(self, catalog: Catalog = DEFAULT_CATALOG) -> float:
        total = 0.0
        for n in self.nodes:
            total += catalog.core.mass if n.is_core else catalog.node.mass
            total += n.ballast * catalog.ballast.mass_per_unit
            total += n.batteries * catalog.battery_pack.mass_per_unit
        for lk in self.links:
            total += lk.kind.spec(catalog).mass_for(self.link_length(lk))
        for w in self.wheels:
            total += wheel_mass(w, catalog)
        total += len(self.thrusters) * catalog.thruster.mass
        total += len(self.hinges) * catalog.hinge.mass
        total += len(self.balloons) * catalog.balloon.mass
        total += len(self.gyros) * catalog.gyro.mass
        return total

    def lift(self, catalog: Catalog = DEFAULT_CATALOG) -> float:
        """Upward pull of all the balloons, in newtons."""
        return len(self.balloons) * catalog.balloon.lift

    # ---- editing -------------------------------------------------------------------------

    def _next_id(self) -> int:
        parts: list[_Part] = [
            *self.nodes,
            *self.links,
            *self.wheels,
            *self.thrusters,
            *self.hinges,
            *self.balloons,
            *self.gyros,
        ]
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
        target.batteries = 0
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

    def attach_wheel(
        self, node_id: int, kind: WheelKind, size: WheelSize = WheelSize.MEDIUM
    ) -> Wheel:
        node = self.node(node_id)
        if node.is_core:
            raise DesignError("wheels cannot be attached to the core")
        if (existing := self.wheel_on(node_id)) is not None:
            self.wheels.remove(existing)
        wheel = Wheel(id=self._next_id(), node=node_id, kind=kind, size=size)
        self.wheels.append(wheel)
        return wheel

    def cycle_wheel_size(self, wheel_id: int) -> Wheel:
        """Step a wheel through small → medium → large → small."""
        wheel = next((w for w in self.wheels if w.id == wheel_id), None)
        if wheel is None:
            raise DesignError(f"no wheel {wheel_id}")
        sizes = list(WheelSize)
        wheel.size = sizes[(sizes.index(wheel.size) + 1) % len(sizes)]
        return wheel

    def add_thruster(self, link_id: int, toward: int) -> Thruster:
        """Mount a thruster on a rigid link, pushing toward one of its ends (replaces any).

        Rockets light in list order, so one that replaces another keeps its place."""
        lk = self.link(link_id)
        if not lk.kind.is_rigid:
            raise DesignError("thrusters need a rigid link (beam, wing or skid)")
        if toward not in (lk.a, lk.b):
            raise DesignError("a thruster must point at an end of its link")
        thruster = Thruster(id=self._next_id(), link=link_id, toward=toward)
        if (existing := self.thruster_on(link_id)) is not None:
            self.thrusters[self.thrusters.index(existing)] = thruster
        else:
            self.thrusters.append(thruster)
        return thruster

    def add_hinge(self, node_id: int, link_a: int, link_b: int) -> Hinge:
        """Put a motor hinge between two rigid links at a node they share (replaces any)."""
        self.node(node_id)
        if link_a == link_b:
            raise DesignError("a hinge joins two different links")
        for lk in (self.link(link_a), self.link(link_b)):
            if not lk.kind.is_rigid:
                raise DesignError("hinges need rigid links (beam, wing or skid)")
            if node_id not in (lk.a, lk.b):
                raise DesignError("both links must meet at the hinge node")
        if (existing := self.hinge_at(node_id)) is not None:
            self.hinges.remove(existing)
        hinge = Hinge(id=self._next_id(), node=node_id, link_a=link_a, link_b=link_b)
        self.hinges.append(hinge)
        return hinge

    def flip_hinge(self, hinge_id: int) -> Hinge:
        """Reverse the direction a hinge swings in."""
        hinge = next((h for h in self.hinges if h.id == hinge_id), None)
        if hinge is None:
            raise DesignError(f"no hinge {hinge_id}")
        hinge.swing_deg = -hinge.swing_deg
        return hinge

    def add_balloon(self, node_id: int) -> Balloon:
        """Tie a balloon to a node (one per node)."""
        self.node(node_id)
        if self.balloon_on(node_id) is not None:
            raise DesignError("that node already has a balloon")
        balloon = Balloon(id=self._next_id(), node=node_id)
        self.balloons.append(balloon)
        return balloon

    def add_gyro(self, link_id: int) -> Gyro:
        """Mount a gyro stabiliser on a rigid link (one per link)."""
        lk = self.link(link_id)
        if not lk.kind.is_rigid:
            raise DesignError("gyros need a rigid link (beam, wing or skid)")
        if self.gyro_on(link_id) is not None:
            raise DesignError("that link already has a gyro")
        gyro = Gyro(id=self._next_id(), link=link_id)
        self.gyros.append(gyro)
        return gyro

    def change_ballast(self, node_id: int, delta: int, catalog: Catalog = DEFAULT_CATALOG) -> None:
        n = self.node(node_id)
        if n.batteries and delta > 0:
            raise DesignError("that node carries a battery pack")
        n.ballast = max(0, min(catalog.ballast.max_units, n.ballast + delta))

    def change_batteries(
        self, node_id: int, delta: int, catalog: Catalog = DEFAULT_CATALOG
    ) -> None:
        n = self.node(node_id)
        if n.is_core and delta > 0:
            raise DesignError("battery packs go on a node, not on the core")
        if n.ballast and delta > 0:
            raise DesignError("that node carries ballast")
        n.batteries = max(0, min(catalog.battery_pack.max_units, n.batteries + delta))

    def battery_capacity(self, base_j: float, catalog: Catalog = DEFAULT_CATALOG) -> float:
        """The built-in battery plus every pack, in joules."""
        packs = sum(n.batteries for n in self.nodes)
        return base_j + packs * catalog.battery_pack.capacity_j

    def remove_node(self, node_id: int) -> None:
        """Remove a node and everything attached to it."""
        node = self.node(node_id)
        for lk in self.links_of(node_id):
            self._drop_link_attachments(lk.id)
        self.hinges = [h for h in self.hinges if h.node != node_id]
        self.links = [lk for lk in self.links if node_id not in (lk.a, lk.b)]
        self.wheels = [w for w in self.wheels if w.node != node_id]
        self.balloons = [b for b in self.balloons if b.node != node_id]
        self.nodes.remove(node)

    def remove_link(self, link_id: int) -> None:
        """Remove a link and the thruster, gyro or hinges mounted on it."""
        self._drop_link_attachments(link_id)
        self.links = [lk for lk in self.links if lk.id != link_id]

    def remove_wheel(self, wheel_id: int) -> None:
        self.wheels = [w for w in self.wheels if w.id != wheel_id]

    def remove_thruster(self, thruster_id: int) -> None:
        self.thrusters = [t for t in self.thrusters if t.id != thruster_id]

    def remove_hinge(self, hinge_id: int) -> None:
        self.hinges = [h for h in self.hinges if h.id != hinge_id]

    def remove_balloon(self, balloon_id: int) -> None:
        self.balloons = [b for b in self.balloons if b.id != balloon_id]

    def remove_gyro(self, gyro_id: int) -> None:
        self.gyros = [g for g in self.gyros if g.id != gyro_id]

    def _drop_link_attachments(self, link_id: int) -> None:
        self.thrusters = [t for t in self.thrusters if t.link != link_id]
        self.gyros = [g for g in self.gyros if g.link != link_id]
        self.hinges = [h for h in self.hinges if link_id not in (h.link_a, h.link_b)]


def wheel_radius(wheel: Wheel, catalog: Catalog = DEFAULT_CATALOG) -> float:
    return catalog.wheel_sizes[wheel.size].radius


def wheel_mass(wheel: Wheel, catalog: Catalog = DEFAULT_CATALOG) -> float:
    base = catalog.motor_wheel.mass if wheel.kind is WheelKind.MOTOR else catalog.wheel.mass
    return base * catalog.wheel_sizes[wheel.size].mass_scale
