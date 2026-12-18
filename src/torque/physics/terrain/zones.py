"""Zones: named stretches of track, each with its own hills and its own kind of obstacle.

The track after the start pad is a sequence of zones. The first cycle introduces each zone
kind once, from easy to hard; after that zones are drawn at random (never the same kind
twice in a row) with a short Meadow rest after every few. Each zone has a level that grows
along the track, and its severity (feature size, density, hill height) follows the level.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from enum import StrEnum

from torque.config import TerrainConfig
from torque.physics.terrain.caves import Cave, build_cave
from torque.physics.terrain.features import BUILDERS, Feature, FeatureKind
from torque.physics.terrain.gauntlet import Obstacle, build_gauntlet
from torque.physics.terrain.noise import rng_for

_ZONE_STREAM = 101
_FEATURE_STREAM = 202
_REST_EVERY = 3


class ZoneKind(StrEnum):
    MEADOW = "meadow"
    HILLS = "hills"
    ROCKS = "rocks"
    BADLANDS = "badlands"
    CANYON = "canyon"
    JUMPS = "jumps"
    CAVE = "cave"
    RIVER = "river"
    ICE = "ice"
    BOG = "bog"
    GAUNTLET = "gauntlet"

    @property
    def display_name(self) -> str:
        return _TITLES[self]


_TITLES = {
    ZoneKind.MEADOW: "Meadow",
    ZoneKind.HILLS: "Rolling Hills",
    ZoneKind.ROCKS: "Rock Field",
    ZoneKind.BADLANDS: "Badlands",
    ZoneKind.CANYON: "Canyon",
    ZoneKind.JUMPS: "Jump Park",
    ZoneKind.CAVE: "Cavern",
    ZoneKind.RIVER: "River",
    ZoneKind.ICE: "Ice Field",
    ZoneKind.BOG: "Bog",
    ZoneKind.GAUNTLET: "Gauntlet",
}


@dataclass(frozen=True, slots=True)
class ZoneStyle:
    hills: tuple[float, float, float, float]
    """Amplitudes (m) of the four noise layers at severity 1."""
    features: tuple[tuple[FeatureKind, float], ...] = ()
    """Feature kinds with their relative weights."""
    spacing_m: tuple[float, float] = (8.0, 14.0)
    """Flat run-up between consecutive features at severity 1."""


STYLES: dict[ZoneKind, ZoneStyle] = {
    ZoneKind.MEADOW: ZoneStyle(hills=(1.2, 0.35, 0.12, 0.04)),
    ZoneKind.HILLS: ZoneStyle(hills=(4.5, 1.5, 0.35, 0.06)),
    ZoneKind.ROCKS: ZoneStyle(
        hills=(1.5, 0.5, 0.15, 0.05),
        features=((FeatureKind.ROCKS, 1.0),),
        spacing_m=(4.0, 10.0),
    ),
    ZoneKind.BADLANDS: ZoneStyle(
        hills=(1.2, 0.4, 0.1, 0.03),
        features=((FeatureKind.MESA, 1.0), (FeatureKind.SUNKEN, 1.0)),
        spacing_m=(4.0, 9.0),
    ),
    ZoneKind.CANYON: ZoneStyle(
        hills=(1.5, 0.5, 0.1, 0.03),
        features=((FeatureKind.DITCH, 1.0), (FeatureKind.GAP, 1.0)),
        spacing_m=(8.0, 14.0),
    ),
    ZoneKind.JUMPS: ZoneStyle(
        hills=(0.8, 0.3, 0.1, 0.03),
        features=((FeatureKind.KICKER, 1.0),),
        spacing_m=(16.0, 26.0),
    ),
    ZoneKind.CAVE: ZoneStyle(
        hills=(1.0, 0.35, 0.1, 0.03),
        features=((FeatureKind.ROCKS, 1.0),),
        spacing_m=(12.0, 20.0),
    ),
    ZoneKind.RIVER: ZoneStyle(
        hills=(0.6, 0.25, 0.08, 0.03),
        features=((FeatureKind.POOL, 1.0),),
        spacing_m=(14.0, 22.0),
    ),
    ZoneKind.ICE: ZoneStyle(
        hills=(1.4, 0.45, 0.08, 0.02),
        features=((FeatureKind.ICE, 1.0),),
        spacing_m=(4.0, 8.0),
    ),
    ZoneKind.GAUNTLET: ZoneStyle(hills=(0.5, 0.2, 0.06, 0.02)),
    ZoneKind.BOG: ZoneStyle(
        hills=(0.7, 0.25, 0.08, 0.03),
        features=((FeatureKind.MUD, 1.0),),
        spacing_m=(6.0, 12.0),
    ),
}

FIRST_CYCLE = (
    ZoneKind.HILLS,
    ZoneKind.ROCKS,
    ZoneKind.BOG,
    ZoneKind.CANYON,
    ZoneKind.RIVER,
    ZoneKind.ICE,
    ZoneKind.CAVE,
    ZoneKind.BADLANDS,
    ZoneKind.GAUNTLET,
    ZoneKind.JUMPS,
)
HARD_KINDS = FIRST_CYCLE


@dataclass(frozen=True, slots=True)
class Zone:
    index: int
    kind: ZoneKind
    level: int
    """0 for meadows; counts the hard zones so far for the rest."""
    start: float
    end: float
    severity: float
    features: tuple[Feature, ...] = ()
    cave: Cave | None = None
    """The rock roof over a Cavern zone."""
    obstacles: tuple[Obstacle, ...] = ()
    """The moving obstacles of a Gauntlet zone."""

    @property
    def style(self) -> ZoneStyle:
        return STYLES[self.kind]

    @property
    def display_name(self) -> str:
        return self.kind.display_name

    def feature_at(self, x: float) -> Feature | None:
        """The feature whose span contains ``x``, if any."""
        if not self.features:
            return None
        i = bisect.bisect_right([f.start for f in self.features], x) - 1
        if i < 0 or x >= self.features[i].end:
            return None
        return self.features[i]

    def feature_height(self, x: float) -> float:
        feature = self.feature_at(x)
        return feature.height(x) if feature is not None else 0.0

    def knot_xs(self, x0: float, x1: float) -> list[float]:
        return [
            k for f in self.features if f.end >= x0 and f.start <= x1 for k in f.knot_xs(x0, x1)
        ]


class ZonePlan:
    """Lazily extends the zone sequence for one seed. Deterministic and append-only."""

    def __init__(self, seed: int, config: TerrainConfig) -> None:
        self.seed = seed
        self.config = config
        self._zones: list[Zone] = []
        self._starts: list[float] = []
        self._hard_count = 0
        self._append(ZoneKind.MEADOW, config.start_pad_m, config.first_zone_m)

    @property
    def zones(self) -> list[Zone]:
        return list(self._zones)

    def zone(self, index: int) -> Zone:
        while index >= len(self._zones):
            self._extend()
        return self._zones[index]

    def zone_at(self, x: float) -> Zone:
        while self._zones[-1].end <= x:
            self._extend()
        i = bisect.bisect_right(self._starts, x) - 1
        return self._zones[max(0, i)]

    def zones_between(self, x0: float, x1: float) -> list[Zone]:
        first = self.zone_at(x0).index
        last = self.zone_at(x1).index
        return [self._zones[i] for i in range(first, last + 1)]

    # ---- planning ------------------------------------------------------------------------

    def _extend(self) -> None:
        cfg = self.config
        last = self._zones[-1]
        rng = rng_for(self.seed, _ZONE_STREAM, len(self._zones))
        if self._hard_count < len(FIRST_CYCLE):
            kind = FIRST_CYCLE[self._hard_count]
        elif last.kind is not ZoneKind.MEADOW and self._hard_count % _REST_EVERY == 0:
            self._append(ZoneKind.MEADOW, last.end, cfg.rest_zone_m)
            return
        else:
            previous = next(z.kind for z in reversed(self._zones) if z.kind is not ZoneKind.MEADOW)
            kind = rng.choice([k for k in HARD_KINDS if k is not previous])
        self._hard_count += 1
        lo, hi = cfg.zone_length_m
        self._append(kind, last.end, rng.uniform(lo, hi))

    def _append(self, kind: ZoneKind, start: float, length: float) -> None:
        cfg = self.config
        index = len(self._zones)
        level = 0 if kind is ZoneKind.MEADOW else self._hard_count
        severity = min(cfg.max_severity, 1.0 + cfg.severity_growth * max(0, level - 1))
        end = start + length
        features = self._place_features(index, kind, start, end, severity)
        obstacles: tuple[Obstacle, ...] = ()
        if kind is ZoneKind.GAUNTLET and cfg.amplitude_scale > 0.0:
            features, obstacles = build_gauntlet(
                self.seed, index, start, end, severity, margin=cfg.feature_margin_m
            )
        cave = None
        if kind is ZoneKind.CAVE and cfg.amplitude_scale > 0.0:
            cave = build_cave(self.seed, index, start, end, severity)
        self._zones.append(
            Zone(index, kind, level, start, end, severity, features, cave, obstacles)
        )
        self._starts.append(start)

    def _place_features(
        self, index: int, kind: ZoneKind, start: float, end: float, severity: float
    ) -> tuple[Feature, ...]:
        style = STYLES[kind]
        if not style.features or self.config.amplitude_scale == 0.0:
            return ()
        rng = rng_for(self.seed, _FEATURE_STREAM, index)
        kinds = [k for k, _ in style.features]
        weights = [w for _, w in style.features]
        lo, hi = style.spacing_m
        density = severity**0.5
        margin = self.config.feature_margin_m
        x = start + margin
        limit = end - margin
        placed: list[Feature] = []
        while True:
            x += rng.uniform(lo, hi) / density
            feature = BUILDERS[rng.choices(kinds, weights)[0]](rng, x, severity)
            if feature.end > limit:
                break
            placed.append(feature)
            x = feature.end
        return tuple(placed)
