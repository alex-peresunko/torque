"""Frozen configuration shared by all layers. Holds data only, no behaviour."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class BuildArea:
    """Rectangle (metres, design space) in which nodes may be placed."""

    min_x: float = -4.0
    max_x: float = 4.0
    min_y: float = 0.0
    max_y: float = 4.0

    def contains(self, x: float, y: float) -> bool:
        return self.min_x <= x <= self.max_x and self.min_y <= y <= self.max_y


@dataclass(frozen=True, slots=True)
class GameRules:
    budget: int = 1000
    battery_capacity_j: float = 300_000.0
    build_area: BuildArea = field(default_factory=BuildArea)
    stuck_window_s: float = 5.0
    stuck_min_progress_m: float = 0.5
    stopped_speed_mps: float = 0.2
    stopped_grace_s: float = 2.0
    fuel_refill_fraction: float = 1.0
    """Share of the battery a fuel box restores (capped at full)."""
    fuel_pickup_radius_m: float = 1.0
    """How close a part of the vehicle must come to a fuel box to take it."""
    battery_range_m: float = 300.0
    """Forward distance the built-in battery lasts on distance drain alone.

    Every motor wheel under throttle draws on top (more for big wheels), along with the
    work it does, so with motors running a full battery falls short of any three gaps
    between fuel boxes (at least 200 m): a vehicle can skip at most one box. Battery
    packs (heavy) stretch it.
    """


@dataclass(frozen=True, slots=True)
class PhysicsConfig:
    dt: float = 1.0 / 120.0
    gravity: float = -9.81
    iterations: int = 30
    max_substeps: int = 8
    spawn_clearance_m: float = 0.15
    rolling_resistance: float = 0.04
    """Rolling-resistance coefficient (Crr): brakes every wheel by this share of its ground load."""


@dataclass(frozen=True, slots=True)
class TerrainConfig:
    chunk_length_m: float = 40.0
    segment_length_m: float = 0.5
    start_pad_m: float = 15.0
    pad_fade_m: float = 15.0
    """Distance over which the hills fade in after the flat start pad."""
    first_zone_m: float = 45.0
    """Length of the opening Meadow."""
    zone_length_m: tuple[float, float] = (80.0, 110.0)
    """Length range of the obstacle zones."""
    rest_zone_m: float = 40.0
    """Length of the Meadow rests between groups of hard zones."""
    zone_blend_m: float = 12.0
    """Hill sizes blend between neighbouring zones over this distance."""
    feature_margin_m: float = 10.0
    """Calm run-in and run-out at each end of a zone: no features here."""
    severity_growth: float = 0.15
    """Extra feature size and density per zone level."""
    max_severity: float = 3.0
    amplitude_scale: float = 1.0
    """Global multiplier on hills and features (0 = flat ground, useful for tests)."""
    friction: float = 0.9
    ice_friction: float = 0.1
    """Grip on an Ice Field's ice sheets."""
    mud_friction: float = 0.4
    """Grip on the bottom of a Bog's mud pits."""
    wind: bool = True
    """Blow the zones' wind (off makes still air, useful for tests)."""
    keep_behind_m: float = 40.0
    generate_ahead_m: float = 80.0


@dataclass(frozen=True, slots=True)
class DisplayConfig:
    width: int = 1280
    height: int = 720
    resizable: bool = True
    min_width: int = 1024
    min_height: int = 640
    """Smallest window the layout is designed for (toolbar + workspace + side panel)."""
    fps: int = 60
    pixels_per_metre: float = 60.0
    title: str = "Torque"


@dataclass(frozen=True, slots=True)
class AudioConfig:
    enabled: bool = True
    """Start with sound on (V toggles it in game)."""
    volume: float = 0.7
    """Master volume, 0..1."""


@dataclass(frozen=True, slots=True)
class Config:
    rules: GameRules = field(default_factory=GameRules)
    physics: PhysicsConfig = field(default_factory=PhysicsConfig)
    terrain: TerrainConfig = field(default_factory=TerrainConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
