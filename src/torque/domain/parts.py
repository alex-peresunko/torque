"""Part catalogue. Values mirror ``docs/parts.md``; keep the two in sync."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class PartKind(StrEnum):
    NODE = "node"
    CORE = "core"
    BEAM = "beam"
    SPRING = "spring"
    WHEEL = "wheel"
    MOTOR_WHEEL = "motor_wheel"
    BALLAST = "ballast"
    BATTERY_PACK = "battery_pack"
    ROPE = "rope"
    PISTON = "piston"
    WING = "wing"
    SKID = "skid"
    THRUSTER = "thruster"
    HINGE = "hinge"
    BUNGEE = "bungee"
    BALLOON = "balloon"
    GYRO = "gyro"


class WheelSize(StrEnum):
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"

    @property
    def label(self) -> str:
        return self.value[0].upper()


class LinkSpec(Protocol):
    """What every kind of link (anything joining two nodes) has in common."""

    @property
    def min_length(self) -> float: ...

    @property
    def max_length(self) -> float: ...

    def cost_for(self, length: float) -> float: ...

    def mass_for(self, length: float) -> float: ...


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
    friction: float = 0.7

    def cost_for(self, length: float) -> float:
        return self.cost_per_m * length

    def mass_for(self, length: float) -> float:
        return self.mass_per_m * length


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

    def cost_for(self, length: float) -> float:
        return float(self.cost)

    def mass_for(self, length: float) -> float:
        return self.mass


@dataclass(frozen=True, slots=True)
class RopeSpec:
    """A cable: holds two nodes at most its build length apart, goes slack when pushed."""

    cost_per_m: float = 2.0
    mass_per_m: float = 0.3
    min_length: float = 0.3
    max_length: float = 5.0

    def cost_for(self, length: float) -> float:
        return self.cost_per_m * length

    def mass_for(self, length: float) -> float:
        return self.mass_per_m * length


@dataclass(frozen=True, slots=True)
class BungeeSpec:
    """An elastic cord: slack when pushed, pulls back harder the further it is stretched."""

    cost_per_m: float = 4.0
    mass_per_m: float = 0.4
    min_length: float = 0.3
    max_length: float = 4.0
    pull_n: float = 2_500.0
    """Pull at double its build length; stiffness is ``pull_n / length``, so long cords are
    softer."""
    damping: float = 25.0
    stretch: float = 1.0
    """Furthest it stretches, as a fraction of its build length; beyond that it is taut."""

    def cost_for(self, length: float) -> float:
        return self.cost_per_m * length

    def mass_for(self, length: float) -> float:
        return self.mass_per_m * length

    def stiffness_for(self, length: float) -> float:
        return self.pull_n / max(length, 1e-6)


@dataclass(frozen=True, slots=True)
class PistonSpec:
    """A linear actuator: toggles between its build length and ``1 + extension`` times it."""

    cost: int = 60
    mass: float = 4.0
    min_length: float = 0.5
    max_length: float = 3.0
    extension: float = 0.5
    """Extra length when extended, as a fraction of the build length."""
    max_force: float = 6_000.0
    """Force the piston can push or pull with; beyond it, it yields instead of breaking."""
    speed: float = 1.2
    """Extension speed in m/s."""

    def cost_for(self, length: float) -> float:
        return float(self.cost)

    def mass_for(self, length: float) -> float:
        return self.mass


@dataclass(frozen=True, slots=True)
class WingSpec:
    """A rigid flat plate that feels air: force ``-k * L * (v.n) * |v|`` along its normal."""

    cost_per_m: float = 15.0
    mass_per_m: float = 1.0
    min_length: float = 0.5
    max_length: float = 3.0
    thickness: float = 0.06
    friction: float = 0.7
    lift_k: float = 8.0
    """Aerodynamic coefficient per metre of span in N·s²/m³
    (half air density times drag coefficient)."""
    skin_drag: float = 0.005
    """Drag along the airflow at any angle, as a share of ``lift_k``: it caps the
    lift-to-drag ratio near 7."""
    stall_deg: float = 15.0
    """Angle of attack where the wing starts to stall and lose lift."""
    stall_span_deg: float = 10.0
    """Degrees past ``stall_deg`` over which the lift falls to ``stall_lift``."""
    stall_lift: float = 0.35
    """Share of the lift left once fully stalled; the drag stays."""
    top_speed_short: float = 43.0
    """Airspeed (m/s) a wing of zero span could take; longer wings flutter sooner."""
    top_speed_loss_per_m: float = 6.0
    """Top speed lost per metre of span (m/s)."""
    flutter_s: float = 0.6
    """Time over its top speed that a wing lasts before it snaps."""

    def cost_for(self, length: float) -> float:
        return self.cost_per_m * length

    def mass_for(self, length: float) -> float:
        return self.mass_per_m * length

    def top_speed_for(self, length: float) -> float:
        """Airspeed (m/s) above which a wing of this span flutters and then snaps."""
        return self.top_speed_short - self.top_speed_loss_per_m * length


@dataclass(frozen=True, slots=True)
class SkidSpec:
    """A thick, slippery, tough rigid plate for scraping over obstacles."""

    cost_per_m: float = 12.0
    mass_per_m: float = 3.0
    min_length: float = 0.3
    max_length: float = 3.0
    thickness: float = 0.12
    """Thicker than a node, so the plate (not the nodes) touches the ground."""
    friction: float = 0.15

    def cost_for(self, length: float) -> float:
        return self.cost_per_m * length

    def mass_for(self, length: float) -> float:
        return self.mass_per_m * length


@dataclass(frozen=True, slots=True)
class ThrusterSpec:
    """A one-shot solid rocket on a rigid link. The thrust key lights the next unused one;
    it pushes along its link until it burns out, and stays on as a spent tube."""

    cost: int = 60
    mass: float = 3.0
    force: float = 500.0
    burn_s: float = 2.5
    """How long one rocket burns once lit. Solid fuel: it takes nothing from the battery."""


@dataclass(frozen=True, slots=True)
class HingeSpec:
    """A motor between two rigid links at a shared node; swings by ``swing_deg`` on toggle."""

    cost: int = 70
    mass: float = 2.0
    max_torque: float = 1_200.0
    swing_deg: float = 90.0
    rate: float = 3.0
    """Top swing speed in rad/s."""


@dataclass(frozen=True, slots=True)
class BalloonSpec:
    """A helium balloon tied to a node: a steady upward pull, plus air drag."""

    cost: int = 40
    mass: float = 0.3
    lift: float = 130.0
    """Upward force in newtons (enough to carry about 13 kg)."""
    drag_k: float = 0.6
    """Air drag coefficient in N·s²/m²: force ``-k |v| v`` at the node."""
    string_m: float = 0.9
    """Drawn string length (cosmetic)."""
    radius_m: float = 0.3
    """Drawn balloon radius (cosmetic)."""


@dataclass(frozen=True, slots=True)
class GyroSpec:
    """A gyro stabiliser on a rigid link: turns the vehicle back to its build angle."""

    cost: int = 90
    mass: float = 4.0
    max_torque: float = 300.0
    gain: float = 4.0
    """Proportional gain from angle error (rad) to commanded spin (rad/s)."""
    max_rate: float = 3.0
    """Top correcting spin in rad/s."""


@dataclass(frozen=True, slots=True)
class WheelSizeSpec:
    radius: float
    cost_scale: float
    mass_scale: float


@dataclass(frozen=True, slots=True)
class WheelSizes:
    """Radius and cost/mass multipliers per wheel size. Motor torque and top spin rate don't
    change with size, so a big driven wheel is faster but pushes less hard."""

    small: WheelSizeSpec = WheelSizeSpec(0.30, 0.6, 0.55)
    medium: WheelSizeSpec = WheelSizeSpec(0.45, 1.0, 1.0)
    large: WheelSizeSpec = WheelSizeSpec(0.70, 1.6, 1.9)

    def __getitem__(self, size: WheelSize) -> WheelSizeSpec:
        match size:
            case WheelSize.SMALL:
                return self.small
            case WheelSize.MEDIUM:
                return self.medium
            case WheelSize.LARGE:
                return self.large


@dataclass(frozen=True, slots=True)
class WheelSpec:
    """Prices and masses are for a medium wheel; see :class:`WheelSizes`."""

    cost: int = 30
    mass: float = 3.0
    friction: float = 1.0


@dataclass(frozen=True, slots=True)
class MotorWheelSpec:
    """Prices and masses are for a medium wheel; see :class:`WheelSizes`."""

    cost: int = 80
    mass: float = 5.0
    friction: float = 1.0
    max_torque: float = 450.0
    max_rate: float = 14.0
    spin_draw: float = 0.3
    """Under throttle the motor draws this share of max torque times its spin, on top of
    the work it does: wheels spinning without grip (air, ice, mud) still use charge. Scaled
    by the wheel's size (its mass scale), so big wheels are fast but thirsty."""
    knee: float = 0.6
    """Full torque up to this share of the top spin rate; it then fades to none at the top."""
    brake: float = 0.3
    """A wheel turning faster than its motor is told to (downhill) is braked with up to this
    share of the full torque."""
    regen: float = 0.5
    """Share of that braking work that goes back into the battery."""


@dataclass(frozen=True, slots=True)
class TyreSpec:
    """Every wheel's tyre: a damped spring between the wheel and its node.

    Stiffness is set per vehicle, so each wheel sags ``sag`` of its radius under an even
    share of the vehicle's weight; light and heavy vehicles ride alike. ``damping_ratio``
    is relative to that share, so landings settle instead of bouncing back. Past ``travel`` of
    the radius the tyre bottoms out on the rim, a hard stop.
    """

    sag: float = 0.08
    damping_ratio: float = 0.3
    """Kept light: pymunk applies spring damping on every solver iteration, so more of it
    turns the tyre rigid against the 0.5 kg node and unsettles the solver."""
    travel: float = 0.18
    slip_from: float = 0.5
    slip_full: float = 3.0
    """A tyre starts to lose grip when its tread slides at ``slip_from`` m/s over the ground,
    and is down to ``slip_grip`` of it at ``slip_full``."""
    slip_grip: float = 0.8


@dataclass(frozen=True, slots=True)
class WaterSpec:
    """How parts behave in a River's water and a Bog's mud.

    Each part displaces some water: fully under, it is pushed up by the weight of that water,
    so a part floats if it displaces more than it weighs. Beams, wings and the driver's cabin
    float; nodes, skids, ballast and wheels (steel rims) sink. Under water every part also
    drags (``-k * size * |v| * v``), and a spinning wheel paddles a little.
    """

    node_kg: float = 0.2
    core_kg: float = 9.0
    beam_kg_per_m: float = 4.0
    wing_kg_per_m: float = 3.0
    skid_kg_per_m: float = 1.0
    wheel_share: float = 0.5
    """A wheel displaces this share of its own mass."""
    drag_k: float = 60.0
    """Water drag per metre of part size, in N·s²/m³."""
    paddle: float = 0.6
    """How well a spinning wheel grips the water (0 = not at all, 1 = like the ground)."""
    breath_s: float = 3.0
    """How long the driver lasts with the core fully under water (or mud)."""
    mud_density: float = 1.6
    """Mud is this much heavier than water, so it holds parts up harder."""
    mud_drag_k: float = 400.0
    """Mud's drag per metre of part size, in N·s²/m³."""
    mud_viscous: float = 900.0
    """Mud's extra drag that holds back even slow parts, in N·s/m per metre of size."""
    mud_paddle: float = 0.3
    """How well a spinning wheel grips the mud."""


@dataclass(frozen=True, slots=True)
class BallastSpec:
    cost_per_unit: int = 5
    mass_per_unit: float = 10.0
    max_units: int = 5


@dataclass(frozen=True, slots=True)
class BatteryPackSpec:
    """Extra cells bolted onto a node: more charge, but heavy (more work for the motors)."""

    cost_per_unit: int = 40
    mass_per_unit: float = 20.0
    capacity_j: float = 150_000.0
    """Half the built-in battery per pack."""
    max_units: int = 2
    radius: float = 0.22
    """Size of the node carrying one pack (a block about 37 by 44 cm)."""
    radius_per_extra: float = 0.08
    """How much each further pack on the node adds to that."""

    def radius_for(self, units: int) -> float:
        return self.radius + self.radius_per_extra * (units - 1)


@dataclass(frozen=True, slots=True)
class JointStrength:
    """How much force each kind of joint takes before it breaks, in newtons.

    This is the single place to tune how sturdy vehicles are. ``scale`` multiplies every
    limit at once; the per-joint values set their balance. A joint breaks when the force it
    transmits, smoothed over ``response_s``, exceeds its limit. The smoothing ignores the
    solver's single-step impulse spikes, so breaking follows real impacts.

    Calibration (starter buggy dropped flat onto level ground, on its tyres): a 2 m drop
    loads its beams to about 2.3 kN, a 4 m drop to about 3.5 kN and a 6 m drop to about
    5.3 kN. So with the defaults it shrugs off bumps and jumps, while a hard landing from a
    high jump snaps joints. Poorly triangulated frames see higher loads and break sooner.
    """

    scale: float = 1.0
    beam_n: float = 5_000.0
    """Pin joints at either end of a rigid beam."""
    buckle_from_m: float = 2.0
    """Beams longer than this buckle under less push than they take in pull (Euler): the
    limit falls with the square of the length."""
    spring_n: float = 4_500.0
    """Total load through a spring (spring force plus its travel limiter)."""
    axle_n: float = 15_000.0
    """Load between a wheel and its node (tyre force plus bottoming out); when it breaks
    the wheel comes off."""
    rope_n: float = 4_000.0
    """Tension a rope takes before it snaps."""
    bungee_n: float = 4_500.0
    """Total pull through a bungee (elastic force plus its stretch limit) before it snaps."""
    skid_n: float = 9_000.0
    """Pin joints at either end of a skid plate (built to take knocks)."""
    response_s: float = 1.0 / 60.0
    """Time constant of the force smoothing (0 disables it)."""

    @property
    def beam(self) -> float:
        return self.beam_n * self.scale

    def buckling(self, length: float) -> float:
        """Push (N) at which a beam of this length folds; short ones just break instead."""
        return self.beam * min(1.0, (self.buckle_from_m / length) ** 2)

    @property
    def spring(self) -> float:
        return self.spring_n * self.scale

    @property
    def axle(self) -> float:
        return self.axle_n * self.scale

    @property
    def rope(self) -> float:
        return self.rope_n * self.scale

    @property
    def bungee(self) -> float:
        return self.bungee_n * self.scale

    @property
    def skid(self) -> float:
        return self.skid_n * self.scale


@dataclass(frozen=True, slots=True)
class Catalog:
    node: NodeSpec = field(default_factory=NodeSpec)
    core: CoreSpec = field(default_factory=CoreSpec)
    beam: BeamSpec = field(default_factory=BeamSpec)
    spring: SpringSpec = field(default_factory=SpringSpec)
    wheel: WheelSpec = field(default_factory=WheelSpec)
    motor_wheel: MotorWheelSpec = field(default_factory=MotorWheelSpec)
    tyre: TyreSpec = field(default_factory=TyreSpec)
    ballast: BallastSpec = field(default_factory=BallastSpec)
    battery_pack: BatteryPackSpec = field(default_factory=BatteryPackSpec)
    wheel_sizes: WheelSizes = field(default_factory=WheelSizes)
    rope: RopeSpec = field(default_factory=RopeSpec)
    piston: PistonSpec = field(default_factory=PistonSpec)
    wing: WingSpec = field(default_factory=WingSpec)
    skid: SkidSpec = field(default_factory=SkidSpec)
    thruster: ThrusterSpec = field(default_factory=ThrusterSpec)
    hinge: HingeSpec = field(default_factory=HingeSpec)
    bungee: BungeeSpec = field(default_factory=BungeeSpec)
    balloon: BalloonSpec = field(default_factory=BalloonSpec)
    gyro: GyroSpec = field(default_factory=GyroSpec)
    water: WaterSpec = field(default_factory=WaterSpec)
    joints: JointStrength = field(default_factory=JointStrength)


DEFAULT_CATALOG = Catalog()
