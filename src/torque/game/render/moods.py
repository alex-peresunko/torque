"""The light and weather of each zone: its time of day, sky, sun, fog and what drifts in the air.

A run is a journey through the day: the Meadow wakes in early gold, storms gather over the
Rock Field, the Canyon burns at sunset, auroras hang over the Ice Field. Every painter takes
its light from the :class:`Mood` under the camera, and moods cross-fade between zones.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from enum import StrEnum
from functools import lru_cache

from torque.game.ui import theme
from torque.physics.terrain import TerrainGenerator, ZoneKind

Color = theme.Color


class Drift(StrEnum):
    """What floats in the air of a zone."""

    PETALS = "petals"
    LEAVES = "leaves"
    MOTES = "motes"
    FIREFLIES = "fireflies"
    SAND = "sand"
    SNOW = "snow"
    SPORES = "spores"
    EMBERS = "embers"


@dataclass(frozen=True, slots=True)
class Mood:
    """One zone's light. Colours and numbers all fade linearly into the next zone's."""

    zenith: Color
    high: Color
    low: Color
    horizon: Color
    """The sky from the top of the screen down to the horizon."""
    sun: Color
    sun_x: float
    sun_y: float
    """Where the sun (or moon) stands, as fractions of the screen; always to the right, so
    painted highlights agree with it."""
    sun_size: float
    """Radius in logical px."""
    fog: Color
    """What distance fades into."""
    light: Color
    """Tint of everything in the foreground: the colour of daylight here."""
    cloud: Color
    cloud_shade: Color
    cover: float
    """0 = clear sky, 1 = overcast."""
    stars: float = 0.0
    aurora: float = 0.0
    moon: float = 0.0
    """1 draws the sun as a moon, with craters."""
    haze: float = 0.5
    """How strongly fog swallows the far hills."""
    glow: float = 1.0
    """Strength of the halo and light shafts around the sun."""
    night: float = 0.0
    """How much lamps and headlights matter."""
    drift: Drift = Drift.MOTES

    @property
    def stops(self) -> tuple[tuple[float, Color], ...]:
        """The sky gradient, from the top of the screen to the horizon."""
        return ((0.0, self.zenith), (0.4, self.high), (0.78, self.low), (1.0, self.horizon))


_MORNING = Mood(
    zenith=(38, 104, 178), high=(92, 164, 212), low=(188, 218, 208), horizon=(255, 226, 172),
    sun=(255, 226, 160), sun_x=0.79, sun_y=0.27, sun_size=30, fog=(236, 228, 200),
    light=(255, 248, 232), cloud=(255, 250, 238), cloud_shade=(166, 188, 214),
    cover=0.42, haze=0.5, drift=Drift.PETALS,
)  # fmt: skip
_NOON = Mood(
    zenith=(20, 82, 172), high=(62, 146, 216), low=(156, 210, 232), horizon=(232, 240, 222),
    sun=(255, 244, 208), sun_x=0.8, sun_y=0.2, sun_size=30, fog=(204, 226, 228),
    light=(255, 252, 244), cloud=(255, 255, 252), cloud_shade=(148, 178, 212),
    cover=0.55, haze=0.45, drift=Drift.LEAVES,
)  # fmt: skip
_STORM = Mood(
    zenith=(34, 42, 62), high=(66, 78, 102), low=(132, 140, 152), horizon=(222, 204, 172),
    sun=(255, 226, 180), sun_x=0.74, sun_y=0.45, sun_size=24, fog=(164, 168, 172),
    light=(206, 212, 226), cloud=(178, 184, 198), cloud_shade=(52, 60, 80),
    cover=0.95, haze=0.6, glow=0.8, night=0.25, drift=Drift.MOTES,
)  # fmt: skip
_MARSH = Mood(
    zenith=(14, 40, 52), high=(40, 82, 80), low=(118, 146, 100), horizon=(226, 210, 128),
    sun=(255, 232, 140), sun_x=0.72, sun_y=0.5, sun_size=34, fog=(154, 168, 116),
    light=(196, 208, 172), cloud=(206, 206, 150), cloud_shade=(52, 86, 84),
    cover=0.5, haze=0.75, night=0.5, drift=Drift.FIREFLIES,
)  # fmt: skip
_SUNSET = Mood(
    zenith=(48, 44, 108), high=(156, 72, 120), low=(248, 128, 84), horizon=(255, 212, 124),
    sun=(255, 226, 150), sun_x=0.73, sun_y=0.45, sun_size=52, fog=(255, 176, 112),
    light=(255, 218, 184), cloud=(255, 170, 116), cloud_shade=(120, 66, 118),
    cover=0.45, haze=0.5, glow=1.3, drift=Drift.SAND,
)  # fmt: skip
_DAWN = Mood(
    zenith=(52, 92, 164), high=(132, 146, 204), low=(238, 178, 186), horizon=(255, 226, 190),
    sun=(255, 218, 178), sun_x=0.76, sun_y=0.42, sun_size=38, fog=(242, 206, 204),
    light=(248, 236, 240), cloud=(255, 214, 204), cloud_shade=(136, 132, 186),
    cover=0.5, haze=0.62, glow=1.1, drift=Drift.MOTES,
)  # fmt: skip
_AURORA = Mood(
    zenith=(6, 12, 38), high=(12, 34, 74), low=(30, 80, 112), horizon=(104, 164, 172),
    sun=(222, 236, 255), sun_x=0.82, sun_y=0.2, sun_size=30, fog=(72, 122, 146),
    light=(150, 180, 226), cloud=(96, 140, 168), cloud_shade=(20, 40, 74),
    cover=0.2, stars=1.0, aurora=1.0, moon=1.0, haze=0.55, glow=0.5, night=0.85,
    drift=Drift.SNOW,
)  # fmt: skip
_CAVERN = Mood(
    zenith=(14, 16, 32), high=(34, 34, 58), low=(82, 72, 96), horizon=(172, 134, 126),
    sun=(255, 214, 180), sun_x=0.76, sun_y=0.42, sun_size=30, fog=(96, 86, 106),
    light=(126, 130, 164), cloud=(120, 104, 124), cloud_shade=(34, 34, 56),
    cover=0.6, stars=0.4, haze=0.6, glow=0.5, night=1.0, drift=Drift.SPORES,
)  # fmt: skip
_CRIMSON = Mood(
    zenith=(34, 18, 54), high=(116, 34, 62), low=(224, 84, 54), horizon=(255, 180, 92),
    sun=(255, 176, 104), sun_x=0.7, sun_y=0.43, sun_size=92, fog=(238, 120, 78),
    light=(255, 196, 166), cloud=(240, 104, 70), cloud_shade=(84, 28, 60),
    cover=0.4, stars=0.25, haze=0.5, glow=1.2, night=0.2, drift=Drift.EMBERS,
)  # fmt: skip
_MOONLIT = Mood(
    zenith=(14, 12, 40), high=(42, 32, 86), low=(104, 70, 130), horizon=(214, 134, 136),
    sun=(255, 236, 224), sun_x=0.78, sun_y=0.25, sun_size=44, fog=(122, 88, 140),
    light=(180, 168, 214), cloud=(146, 104, 158), cloud_shade=(36, 28, 72),
    cover=0.6, stars=0.8, moon=1.0, haze=0.6, glow=0.6, night=0.8, drift=Drift.EMBERS,
)  # fmt: skip
_MAGIC = Mood(
    zenith=(34, 58, 146), high=(112, 100, 196), low=(246, 148, 172), horizon=(255, 222, 158),
    sun=(255, 232, 176), sun_x=0.77, sun_y=0.38, sun_size=42, fog=(255, 190, 180),
    light=(255, 232, 222), cloud=(255, 184, 176), cloud_shade=(122, 96, 180),
    cover=0.5, stars=0.15, haze=0.5, glow=1.2, drift=Drift.PETALS,
)  # fmt: skip
WORKSHOP = Mood(
    zenith=(12, 18, 44), high=(30, 44, 88), low=(98, 82, 128), horizon=(236, 150, 116),
    sun=(255, 206, 150), sun_x=0.66, sun_y=0.58, sun_size=26, fog=(120, 92, 126),
    light=(255, 255, 255), cloud=(196, 122, 128), cloud_shade=(40, 44, 88),
    cover=0.45, stars=0.7, haze=0.6, glow=0.8, drift=Drift.MOTES,
)  # fmt: skip
"""Blue hour outside the workshop, behind the build area."""

MOODS: dict[ZoneKind, Mood] = {
    ZoneKind.MEADOW: _MORNING,
    ZoneKind.HILLS: _NOON,
    ZoneKind.ROCKS: _STORM,
    ZoneKind.BOG: _MARSH,
    ZoneKind.CANYON: _SUNSET,
    ZoneKind.RIVER: _DAWN,
    ZoneKind.ICE: _AURORA,
    ZoneKind.CAVE: _CAVERN,
    ZoneKind.BADLANDS: _CRIMSON,
    ZoneKind.GAUNTLET: _MOONLIT,
    ZoneKind.JUMPS: _MAGIC,
}

FADE_M = 36.0
"""Distance over which one zone's light turns into the next one's."""
_FADE_STEPS = 72


@lru_cache(maxsize=1024)
def _blend(a: ZoneKind, b: ZoneKind, step: int) -> Mood:
    ma, mb = MOODS[a], MOODS[b]
    t = step / _FADE_STEPS
    t = t * t * (3 - 2 * t)
    mixed: dict[str, object] = {}
    for f in fields(Mood):
        va, vb = getattr(ma, f.name), getattr(mb, f.name)
        if isinstance(va, tuple):
            mixed[f.name] = theme.lerp_color(va, vb, t)
        elif isinstance(va, Drift):
            mixed[f.name] = va if t < 0.5 else vb
        else:
            mixed[f.name] = va + (vb - va) * t
    return Mood(**mixed)  # type: ignore[arg-type]


def mood_at(generator: TerrainGenerator, x: float) -> Mood:
    """The light at ``x``, cross-faded around zone boundaries."""
    zone = generator.zone_at(x)
    if x < (zone.start + zone.end) / 2:
        if zone.index == 0:
            return MOODS[zone.kind]
        other = generator.plan.zone(zone.index - 1)
        half = min(FADE_M, zone.end - zone.start, other.end - other.start) / 2
        t = 0.5 + (x - zone.start) / (2 * half)
        first, second = other.kind, zone.kind
    else:
        other = generator.plan.zone(zone.index + 1)
        half = min(FADE_M, zone.end - zone.start, other.end - other.start) / 2
        t = 0.5 - (zone.end - x) / (2 * half)
        first, second = zone.kind, other.kind
    if t <= 0.0 or t >= 1.0:
        return MOODS[zone.kind]
    return _blend(first, second, round(t * _FADE_STEPS))


def lit(color: Color, light: Color) -> Color:
    """``color`` seen in ``light``."""
    return (color[0] * light[0] // 255, color[1] * light[1] // 255, color[2] * light[2] // 255)
