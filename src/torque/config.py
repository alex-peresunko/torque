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
    battery_capacity_j: float = 200_000.0
    build_area: BuildArea = field(default_factory=BuildArea)
    stuck_window_s: float = 5.0
    stuck_min_progress_m: float = 0.5
    stopped_speed_mps: float = 0.2
    stopped_grace_s: float = 2.0


@dataclass(frozen=True, slots=True)
class PhysicsConfig:
    dt: float = 1.0 / 120.0
    gravity: float = -9.81
    iterations: int = 30
    max_substeps: int = 8
    spawn_clearance_m: float = 0.15
    rolling_resistance: float = 0.04
    """Rolling-resistance coefficient (Crr) applied as a braking torque on every wheel."""


@dataclass(frozen=True, slots=True)
class TerrainConfig:
    chunk_length_m: float = 40.0
    segment_length_m: float = 0.5
    start_pad_m: float = 15.0
    ramp_distance_m: float = 600.0
    """Distance after the start pad at which every terrain layer reaches its full amplitude."""
    overdrive_per_km: float = 0.6
    """Extra amplitude (fraction) per km beyond the ramp: the terrain never stops getting harder."""
    amplitude_scale: float = 1.0
    """Global multiplier on all layers (0 = flat ground, useful for tests)."""
    friction: float = 0.9
    keep_behind_m: float = 40.0
    generate_ahead_m: float = 80.0


@dataclass(frozen=True, slots=True)
class DisplayConfig:
    width: int = 1280
    height: int = 720
    fps: int = 60
    pixels_per_metre: float = 60.0
    title: str = "Torque"


@dataclass(frozen=True, slots=True)
class Config:
    rules: GameRules = field(default_factory=GameRules)
    physics: PhysicsConfig = field(default_factory=PhysicsConfig)
    terrain: TerrainConfig = field(default_factory=TerrainConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
