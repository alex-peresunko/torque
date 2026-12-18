"""The pure terrain height function: rolling noise hills plus zone features."""

from __future__ import annotations

from dataclasses import dataclass

from torque.config import TerrainConfig
from torque.physics.terrain.caves import Cave
from torque.physics.terrain.features import Feature, FeatureKind
from torque.physics.terrain.noise import smoothstep, value_noise
from torque.physics.terrain.pools import FREEBOARD_M, MUD_FREEBOARD_M, Pool
from torque.physics.terrain.zones import Zone, ZonePlan

_FILLED = (FeatureKind.POOL, FeatureKind.MUD)
"""Features that hold water or mud."""


@dataclass(frozen=True, slots=True)
class _NoiseLayer:
    wavelength_m: float


_LAYERS = (_NoiseLayer(70.0), _NoiseLayer(23.0), _NoiseLayer(7.5), _NoiseLayer(2.6))


class TerrainGenerator:
    """``height(x)`` for one seed. Pure: depends only on (seed, config, x)."""

    def __init__(self, seed: int, config: TerrainConfig) -> None:
        self.seed = seed
        self.config = config
        self.plan = ZonePlan(seed, config)
        self._pools: dict[float, Pool] = {}

    def zone_at(self, x: float) -> Zone:
        return self.plan.zone_at(x)

    def hill_amplitudes(self, x: float) -> tuple[float, ...]:
        """Noise-layer amplitudes at ``x``, blended smoothly across zone boundaries."""
        cfg = self.config
        if x <= cfg.start_pad_m or cfg.amplitude_scale == 0.0:
            return (0.0,) * len(_LAYERS)
        zone = self.plan.zone_at(x)
        amps = _zone_amplitudes(zone)
        half = cfg.zone_blend_m / 2
        if zone.index > 0 and x < zone.start + half:
            prev = _zone_amplitudes(self.plan.zone(zone.index - 1))
            t = smoothstep((x - zone.start + half) / cfg.zone_blend_m)
            amps = tuple(p + (a - p) * t for p, a in zip(prev, amps, strict=True))
        elif x > zone.end - half:
            nxt = _zone_amplitudes(self.plan.zone(zone.index + 1))
            t = smoothstep((x - zone.end + half) / cfg.zone_blend_m)
            amps = tuple(a + (n - a) * t for a, n in zip(amps, nxt, strict=True))
        fade_in = smoothstep((x - cfg.start_pad_m) / cfg.pad_fade_m)
        scale = cfg.amplitude_scale * fade_in
        return tuple(a * scale for a in amps)

    def height(self, x: float) -> float:
        """Ground height at ``x``: the hills plus any feature."""
        return self.hill_height(x) + self.feature_height(x)

    def hill_height(self, x: float) -> float:
        """The smooth rolling hills alone, without features."""
        if x <= self.config.start_pad_m:
            return 0.0
        total = 0.0
        for k, (layer, amp) in enumerate(zip(_LAYERS, self.hill_amplitudes(x), strict=True)):
            if amp:
                total += amp * value_noise(self.seed, k, x / layer.wavelength_m)
        return total

    def roof(self, x: float) -> float | None:
        """Height of a cave roof over ``x``, or None in the open."""
        if x <= self.config.start_pad_m:
            return None
        cave = self.plan.zone_at(x).cave
        if cave is None or not cave.contains(x):
            return None
        return self.hill_height(x) + cave.clearance(x)

    def caves_between(self, x0: float, x1: float) -> list[Cave]:
        """Caves that reach into [x0, x1]."""
        if x1 <= self.config.start_pad_m:
            return []
        return [
            z.cave
            for z in self.plan.zones_between(max(x0, 0.0), x1)
            if z.cave is not None and z.cave.end >= x0 and z.cave.start <= x1
        ]

    def pools_between(self, x0: float, x1: float) -> list[Pool]:
        """The water or mud in every basin or pit that reaches into [x0, x1]."""
        if self.config.amplitude_scale == 0.0 or x1 <= self.config.start_pad_m:
            return []
        out: list[Pool] = []
        for zone in self.plan.zones_between(max(x0, 0.0), x1):
            for f in zone.features:
                if f.kind in _FILLED and f.end >= x0 and f.start <= x1:
                    out.append(self._pool(f))
        return out

    def water_level(self, x: float) -> float | None:
        """Height of the water (or mud) surface over ``x``, or None where there is none."""
        pool = self.pool_at(x)
        return pool.level if pool is not None else None

    def pool_at(self, x: float) -> Pool | None:
        """The water or mud over ``x``, if any."""
        feature = self.feature_at(x)
        if feature is None or feature.kind not in _FILLED:
            return None
        return self._pool(feature)

    def friction_at(self, x: float) -> float:
        """Grip of the ground at ``x``: ice and the bottom of mud are slippery."""
        cfg = self.config
        feature = self.feature_at(x)
        if feature is None:
            return cfg.friction
        if feature.kind is FeatureKind.ICE:
            return cfg.ice_friction
        if feature.kind is FeatureKind.MUD:
            return cfg.mud_friction
        return cfg.friction

    def _pool(self, feature: Feature) -> Pool:
        pool = self._pools.get(feature.start)
        if pool is None:
            bank = min(self.hill_height(feature.start), self.hill_height(feature.end))
            mud = feature.kind is FeatureKind.MUD
            pool = Pool(
                feature.start,
                feature.end,
                bank - (MUD_FREEBOARD_M if mud else FREEBOARD_M),
                mud=mud,
            )
            self._pools[feature.start] = pool
        return pool

    def feature_at(self, x: float) -> Feature | None:
        if x <= self.config.start_pad_m:
            return None
        return self.plan.zone_at(x).feature_at(x)

    def feature_height(self, x: float) -> float:
        feature = self.feature_at(x)
        if feature is None:
            return 0.0
        return feature.height(x) * self.config.amplitude_scale

    def knot_xs(self, x0: float, x1: float) -> list[float]:
        """Feature corner positions in [x0, x1]; sampling them keeps walls and edges sharp."""
        if self.config.amplitude_scale == 0.0 or x1 <= self.config.start_pad_m:
            return []
        return [k for z in self.plan.zones_between(x0, x1) for k in z.knot_xs(x0, x1)]


def _zone_amplitudes(zone: Zone) -> tuple[float, ...]:
    growth = min(zone.severity, 2.0)
    return tuple(a * growth for a in zone.style.hills)
