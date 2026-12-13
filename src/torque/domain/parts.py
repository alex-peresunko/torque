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
class JointStrength:
    """How much force each kind of joint takes before it breaks, in newtons.

    This is the single place to tune how sturdy vehicles are. ``scale`` multiplies every
    limit at once; the per-joint values set their balance. A joint breaks when the force it
    transmits, smoothed over ``response_s``, exceeds its limit. The smoothing ignores the
    solver's single-step impulse spikes, so breaking follows real impacts.

    Calibration (starter buggy dropped flat onto level ground): normal driving loads its
    beams to about 1 kN, a 2 m drop to about 3.9 kN and a 4 m drop to about 5.4 kN. So with
    the defaults it shrugs off bumps and small jumps, while a hard landing from a high jump
    snaps several joints. Poorly triangulated frames see higher loads and break sooner.
    """

    scale: float = 1.0
    beam_n: float = 5_000.0
    """Pin joints at either end of a rigid beam."""
    spring_n: float = 4_500.0
    """Total load through a spring (spring force plus its travel limiter)."""
    axle_n: float = 15_000.0
    """Pivot between a wheel and its node; when it breaks the wheel comes off."""
    response_s: float = 1.0 / 60.0
    """Time constant of the force smoothing (0 disables it)."""

    @property
    def beam(self) -> float:
        return self.beam_n * self.scale

    @property
    def spring(self) -> float:
        return self.spring_n * self.scale

    @property
    def axle(self) -> float:
        return self.axle_n * self.scale


@dataclass(frozen=True, slots=True)
class Catalog:
    node: NodeSpec = field(default_factory=NodeSpec)
    core: CoreSpec = field(default_factory=CoreSpec)
    beam: BeamSpec = field(default_factory=BeamSpec)
    spring: SpringSpec = field(default_factory=SpringSpec)
    wheel: WheelSpec = field(default_factory=WheelSpec)
    motor_wheel: MotorWheelSpec = field(default_factory=MotorWheelSpec)
    ballast: BallastSpec = field(default_factory=BallastSpec)
    joints: JointStrength = field(default_factory=JointStrength)


DEFAULT_CATALOG = Catalog()
