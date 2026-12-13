"""Endless, seeded terrain made of zones (Meadow, Hills, Rocks, Badlands, Canyon, Jumps).

``height(x)`` is a pure function of (seed, config, x): rolling value-noise hills whose size
depends on the zone, plus discrete features (steps, ditches, gaps, kickers, rock fields).
The same seed always gives the same track, and streamed chunks join exactly.
"""

from torque.physics.terrain.features import Feature, FeatureKind
from torque.physics.terrain.generator import TerrainGenerator
from torque.physics.terrain.stream import TerrainChunk, TerrainStream
from torque.physics.terrain.zones import Zone, ZoneKind

__all__ = [
    "Feature",
    "FeatureKind",
    "TerrainChunk",
    "TerrainGenerator",
    "TerrainStream",
    "Zone",
    "ZoneKind",
]
