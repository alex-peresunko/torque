"""Part catalogue. Values mirror ``docs/parts.md``; keep the two in sync."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class PartKind(StrEnum):
    NODE = "node"
    CORE = "core"
    BEAM = "beam"
    SPRING = "spring"
    WHEEL = "wheel"
    MOTOR_WHEEL = "motor_wheel"
    BALLAST = "ballast"


@dataclass(frozen=True, slots=True)
class NodeSpec:
    cost: int = 10
    mass: float = 0.5
    radius: float = 0.10


@dataclass(frozen=True, slots=True)
class CoreSpec:
    cost: int = 0
    mass: float = 5.0
    radius: float = 0.25


@dataclass(frozen=True, slots=True)
class BeamSpec:
    cost_per_m: float = 5.0
    mass_per_m: float = 2.0
    min_length: float = 0.3
    max_length: float = 4.0
    break_force: float = 9_000.0
    thickness: float = 0.05


@dataclass(frozen=True, slots=True)
class SpringSpec:
    cost: int = 20
    mass: float = 1.0
    min_length: float = 0.4
    max_length: float = 3.0
    stiffness: float = 4_000.0
    damping: float = 180.0
    travel: float = 0.35
    """Allowed compression/extension as a fraction of the rest length."""
    break_force: float = 7_000.0


@dataclass(frozen=True, slots=True)
class WheelSpec:
    cost: int = 30
    mass: float = 3.0
    radius: float = 0.45
    friction: float = 1.0


@dataclass(frozen=True, slots=True)
class MotorWheelSpec:
    cost: int = 80
    mass: float = 5.0
    radius: float = 0.45
    friction: float = 1.0
    max_torque: float = 450.0
    max_rate: float = 14.0


@dataclass(frozen=True, slots=True)
class BallastSpec:
    cost_per_unit: int = 5
    mass_per_unit: float = 10.0
    max_units: int = 5


@dataclass(frozen=True, slots=True)
class Catalog:
    node: NodeSpec = field(default_factory=NodeSpec)
    core: CoreSpec = field(default_factory=CoreSpec)
    beam: BeamSpec = field(default_factory=BeamSpec)
    spring: SpringSpec = field(default_factory=SpringSpec)
    wheel: WheelSpec = field(default_factory=WheelSpec)
    motor_wheel: MotorWheelSpec = field(default_factory=MotorWheelSpec)
    ballast: BallastSpec = field(default_factory=BallastSpec)


DEFAULT_CATALOG = Catalog()
