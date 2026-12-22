"""Colours and fonts. Kept in one place so the look can be restyled easily.

The palette is a "clean flat vector" style: warm-horizon sky, hazy parallax hills,
grass-capped soil, cool steel parts with amber accents and dark navy glass panels.
"""

from __future__ import annotations

import io
import itertools
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources

import pygame

Color = tuple[int, int, int]
RGBA = tuple[int, int, int, int]

# ---- world ------------------------------------------------------------------------------

SKY_STOPS: tuple[tuple[float, Color], ...] = (
    (0.0, (64, 112, 176)),
    (0.55, (140, 186, 222)),
    (0.85, (222, 226, 214)),
    (1.0, (250, 216, 172)),
)
SKY_TOP: Color = SKY_STOPS[0][1]
SKY_BOTTOM: Color = SKY_STOPS[-1][1]
SUN: Color = (255, 236, 196)
CLOUD: Color = (238, 242, 248)
CLOUD_SHADE: Color = (204, 216, 232)

HILL_FAR: Color = (156, 186, 208)
HILL_MID: Color = (122, 164, 164)
HILL_NEAR: Color = (94, 142, 118)

DUST_LIGHT: Color = (236, 222, 196)
"""Sunlit, dry dust that wheel-thrown soil is lightened toward."""
HAZE: Color = (214, 226, 228)
"""Aerial-perspective haze that far scenery fades into near the horizon."""
CLOUD_LIGHT: Color = (250, 248, 242)
CLOUD_STREAK: Color = (236, 242, 250)


class Flora(StrEnum):
    """What grows on the background hills of a zone."""

    PINES = "pines"
    BROADLEAF = "broadleaf"
    CACTI = "cacti"
    BARE = "bare"


@dataclass(frozen=True, slots=True)
class Scenery:
    """Colours and shapes of the parallax background for one zone kind."""

    mountain: Color
    mountain_shadow: Color
    snow: Color
    hill_far: Color
    hill_mid: Color
    hill_near: Color
    foliage: Color
    """Tree canopy on the nearest hills; farther trees are tinted toward their hill."""
    trunk: Color
    flora: Flora
    mesa: float
    """0 = rolling hills, 1 = flat-topped mesas."""
    snowline: float
    """Fraction of the mountains' height covered in snow (0 = none)."""


MEADOW_SCENERY = Scenery(
    mountain=(150, 172, 204),
    mountain_shadow=(126, 148, 184),
    snow=(244, 248, 252),
    hill_far=(126, 178, 150),
    hill_mid=(108, 170, 100),
    hill_near=(92, 160, 72),
    foliage=(66, 136, 62),
    trunk=(92, 70, 58),
    flora=Flora.BROADLEAF,
    mesa=0.0,
    snowline=0.42,
)
HILLS_SCENERY = Scenery(
    mountain=(146, 166, 200),
    mountain_shadow=(120, 140, 178),
    snow=(244, 248, 252),
    hill_far=(104, 166, 138),
    hill_mid=(82, 150, 88),
    hill_near=(68, 136, 62),
    foliage=(40, 106, 66),
    trunk=(86, 66, 54),
    flora=Flora.PINES,
    mesa=0.0,
    snowline=0.62,
)
ROCKS_SCENERY = Scenery(
    mountain=(138, 150, 178),
    mountain_shadow=(112, 122, 154),
    snow=(246, 248, 252),
    hill_far=(116, 132, 142),
    hill_mid=(98, 112, 112),
    hill_near=(82, 94, 88),
    foliage=(48, 84, 74),
    trunk=(80, 66, 58),
    flora=Flora.PINES,
    mesa=0.15,
    snowline=0.5,
)
CAVE_SCENERY = Scenery(
    mountain=(122, 128, 150),
    mountain_shadow=(98, 104, 128),
    snow=(232, 236, 244),
    hill_far=(138, 142, 150),
    hill_mid=(112, 114, 118),
    hill_near=(90, 90, 92),
    foliage=(64, 92, 80),
    trunk=(74, 62, 56),
    flora=Flora.PINES,
    mesa=0.3,
    snowline=0.4,
)
RIVER_SCENERY = Scenery(
    mountain=(142, 170, 206),
    mountain_shadow=(118, 146, 186),
    snow=(244, 248, 252),
    hill_far=(110, 150, 196),
    hill_mid=(76, 150, 156),
    hill_near=(66, 142, 88),
    foliage=(48, 124, 82),
    trunk=(88, 68, 56),
    flora=Flora.BROADLEAF,
    mesa=0.0,
    snowline=0.5,
)
ICE_SCENERY = Scenery(
    mountain=(176, 196, 226),
    mountain_shadow=(146, 168, 204),
    snow=(250, 252, 255),
    hill_far=(176, 204, 224),
    hill_mid=(168, 198, 220),
    hill_near=(186, 212, 232),
    foliage=(46, 92, 92),
    trunk=(80, 66, 60),
    flora=Flora.PINES,
    mesa=0.0,
    snowline=0.95,
)
BOG_SCENERY = Scenery(
    mountain=(140, 156, 170),
    mountain_shadow=(118, 132, 148),
    snow=(232, 238, 240),
    hill_far=(104, 132, 96),
    hill_mid=(84, 114, 68),
    hill_near=(66, 94, 50),
    foliage=(78, 104, 54),
    trunk=(76, 62, 50),
    flora=Flora.BARE,
    mesa=0.0,
    snowline=0.3,
)
BADLANDS_SCENERY = Scenery(
    mountain=(220, 110, 84),
    mountain_shadow=(140, 58, 70),
    snow=(240, 214, 196),
    hill_far=(214, 104, 72),
    hill_mid=(180, 72, 52),
    hill_near=(134, 48, 44),
    foliage=(74, 72, 52),
    trunk=(120, 84, 60),
    flora=Flora.CACTI,
    mesa=0.85,
    snowline=0.0,
)
CANYON_SCENERY = Scenery(
    mountain=(228, 134, 96),
    mountain_shadow=(168, 84, 92),
    snow=(244, 226, 206),
    hill_far=(232, 150, 104),
    hill_mid=(216, 118, 74),
    hill_near=(178, 86, 60),
    foliage=(96, 120, 74),
    trunk=(126, 90, 64),
    flora=Flora.CACTI,
    mesa=1.0,
    snowline=0.0,
)
JUMPS_SCENERY = Scenery(
    mountain=(156, 170, 200),
    mountain_shadow=(130, 144, 180),
    snow=(244, 248, 252),
    hill_far=(150, 188, 132),
    hill_mid=(132, 180, 92),
    hill_near=(116, 170, 70),
    foliage=(84, 146, 62),
    trunk=(100, 76, 58),
    flora=Flora.BROADLEAF,
    mesa=0.0,
    snowline=0.36,
)

GRASS: Color = (112, 176, 74)
GRASS_LIGHT: Color = (146, 202, 92)
GRASS_DARK: Color = (72, 128, 54)
TOPSOIL: Color = (132, 96, 64)
GROUND_FILL: Color = (104, 76, 54)
DEEP_SOIL: Color = (66, 49, 40)
PEBBLE: Color = (150, 128, 104)
ROCK: Color = (150, 148, 142)
PEBBLE_DARK: Color = (96, 78, 62)
GROUND_EDGE: Color = GRASS_DARK
MARKER: Color = (40, 48, 62)
FLAG: Color = (238, 90, 80)
FLOWERS: tuple[Color, ...] = ((255, 255, 255), (255, 214, 72), (240, 120, 150), (170, 140, 240))
SHRUB: Color = (150, 140, 84)
SHRUB_DARK: Color = (110, 98, 60)


@dataclass(frozen=True, slots=True)
class GroundPalette:
    cap: Color
    """Surface layer (grass, dry grass, stone, sand...)."""
    cap_light: Color
    cap_dark: Color
    top: Color
    mid: Color
    deep: Color
    pebble: Color
    tufts: bool = True
    flowers: bool = False
    shrubs: bool = False
    """Dry desert scrub on the surface."""
    stones: bool = False
    """Loose stones on the surface."""


MEADOW_GROUND = GroundPalette(
    GRASS, GRASS_LIGHT, GRASS_DARK, TOPSOIL, GROUND_FILL, DEEP_SOIL, PEBBLE, flowers=True
)
HILLS_GROUND = GroundPalette(
    (128, 172, 70),
    (162, 198, 90),
    (86, 126, 52),
    (138, 102, 66),
    (108, 80, 56),
    (70, 52, 42),
    PEBBLE,
)
ROCKS_GROUND = GroundPalette(
    (150, 154, 150),
    (186, 190, 184),
    (102, 106, 108),
    (126, 116, 104),
    (98, 90, 84),
    (66, 62, 60),
    (170, 168, 160),
    tufts=False,
)
CAVE_GROUND = GroundPalette(
    (118, 112, 106),
    (150, 144, 134),
    (82, 78, 74),
    (98, 88, 80),
    (74, 66, 62),
    (50, 46, 46),
    (134, 126, 116),
    tufts=False,
    stones=True,
)
RIVER_GROUND = GroundPalette(
    (104, 168, 78),
    (140, 196, 96),
    (66, 120, 58),
    (118, 92, 66),
    (90, 72, 56),
    (60, 48, 42),
    (150, 140, 120),
    stones=True,
)
ICE_GROUND = GroundPalette(
    (236, 242, 248),
    (252, 254, 255),
    (196, 210, 224),
    (196, 204, 214),
    (118, 112, 116),
    (78, 72, 76),
    (170, 178, 188),
    tufts=False,
    stones=True,
)
BOG_GROUND = GroundPalette(
    (110, 132, 70),
    (140, 158, 88),
    (76, 96, 52),
    (96, 80, 58),
    (76, 62, 48),
    (52, 44, 38),
    (120, 108, 88),
)
ICE: Color = (176, 222, 240)
"""An Ice Field's ice sheets."""
MUD: Color = (84, 60, 40)
"""A Bog's mud."""
CAVE_MIST: Color = (84, 92, 128)
"""Damp air over the cave floor."""
CAVE_WALL: Color = (70, 66, 80)
"""The cave's far wall, seen between its floor and roof."""
CAVE_ROCK: Color = (128, 118, 110)
"""The rock mass over a cave."""
BADLANDS_GROUND = GroundPalette(
    (214, 146, 92),
    (236, 178, 122),
    (166, 98, 62),
    (186, 112, 72),
    (150, 84, 56),
    (104, 58, 44),
    (222, 168, 120),
    tufts=False,
    shrubs=True,
)
CANYON_GROUND = GroundPalette(
    (230, 198, 140),
    (246, 222, 172),
    (186, 146, 96),
    (204, 152, 98),
    (166, 112, 74),
    (112, 74, 54),
    (236, 206, 160),
    tufts=False,
    shrubs=True,
    stones=True,
)
JUMPS_GROUND = GroundPalette(
    (168, 186, 82),
    (196, 210, 110),
    (120, 140, 56),
    (160, 116, 72),
    (124, 88, 58),
    (78, 56, 42),
    PEBBLE,
    flowers=True,
)

# ---- build workspace --------------------------------------------------------------------

BUILD_BG: Color = (22, 30, 46)
BUILD_BG_TOP: Color = (18, 24, 38)
BUILD_AREA: Color = (30, 52, 84)
BUILD_GRID: Color = (42, 70, 106)
BUILD_GRID_MAJOR: Color = (60, 94, 136)
BUILD_AREA_EDGE: Color = (110, 160, 220)
GROUND_LINE: Color = GRASS

# ---- UI -----------------------------------------------------------------------------------

PANEL: Color = (18, 24, 36)
PANEL_RAISED: Color = (28, 36, 52)
PANEL_EDGE: Color = (62, 76, 100)
PANEL_GLINT: Color = (150, 190, 255)
"""Light caught by the rims of panels and buttons."""
TEXT: Color = (236, 240, 246)
TEXT_DIM: Color = (142, 156, 178)
TEXT_FAINT: Color = (94, 108, 132)
ACCENT: Color = (255, 190, 64)
ACCENT_DARK: Color = (196, 132, 28)
OK: Color = (96, 208, 132)
WARN: Color = (246, 190, 72)
ERROR: Color = (240, 92, 82)
SHADOW: RGBA = (0, 0, 0, 90)

BUTTON: Color = (34, 44, 62)
BUTTON_HOVER: Color = (46, 58, 82)
BUTTON_ACTIVE: Color = (255, 190, 64)
KEYCAP: Color = (52, 64, 88)
KEYCAP_EDGE: Color = (84, 100, 130)

# ---- parts --------------------------------------------------------------------------------

BEAM: Color = (176, 188, 204)
BEAM_EDGE: Color = (54, 62, 78)
BEAM_SHINE: Color = (222, 230, 240)
BEAM_BROKEN: Color = (96, 100, 108)
SPRING: Color = (110, 196, 238)
SPRING_BODY: Color = (54, 112, 160)
SPRING_ROD: Color = (196, 206, 218)
NODE: Color = (214, 220, 230)
NODE_EDGE: Color = (40, 46, 58)
BALLAST: Color = (74, 80, 92)
BALLAST_EDGE: Color = (30, 34, 42)
BATTERY_CASE: Color = (48, 54, 62)
BATTERY_EDGE: Color = (20, 24, 30)
BATTERY_CELL: Color = (96, 208, 132)
CORE: Color = (244, 118, 56)
CORE_DARK: Color = (190, 78, 34)
HELMET_TRIM: Color = (250, 242, 228)
VISOR: Color = (34, 52, 74)
VISOR_SHINE: Color = (150, 212, 244)
WHEEL: Color = (36, 38, 44)
WHEEL_TREAD: Color = (58, 62, 70)
WHEEL_RIM: Color = (172, 180, 194)
WHEEL_HUB: Color = (112, 120, 136)
MOTOR_HUB: Color = ACCENT
HIGHLIGHT: Color = (255, 255, 255)
ROPE: Color = (214, 178, 118)
ROPE_DARK: Color = (124, 94, 58)
PISTON_BODY: Color = (88, 98, 118)
PISTON_BAND: Color = ACCENT
PISTON_ROD: Color = (214, 222, 232)
WING: Color = (236, 242, 250)
WING_EDGE: Color = (70, 96, 130)
WING_STRIPE: Color = (90, 170, 230)
SKID: Color = (92, 98, 108)
SKID_EDGE: Color = (34, 38, 46)
SKID_STRIPE: Color = (246, 196, 64)
ROCKET: Color = (226, 74, 66)
ROCKET_DARK: Color = (150, 42, 40)
ROCKET_NOSE: Color = (240, 242, 246)
HOT_METAL: Color = (255, 92, 40)
"""A burning rocket's glowing nozzle."""
SPENT: Color = (92, 84, 82)
SPENT_DARK: Color = (54, 50, 50)
"""A burnt-out rocket: charred and empty."""
NOZZLE: Color = (66, 70, 80)
FLAME_OUTER: Color = (255, 128, 48)
FLAME_INNER: Color = (255, 236, 150)
HINGE: Color = (60, 70, 88)
HINGE_RING: Color = ACCENT
BUNGEE: Color = (228, 70, 96)
BUNGEE_DARK: Color = (110, 26, 44)
BUNGEE_STRIPE: Color = (40, 40, 48)
BALLOONS: tuple[Color, ...] = (
    (236, 72, 84),
    (250, 196, 60),
    (76, 168, 240),
    (236, 110, 196),
    (110, 210, 130),
)
BALLOON_STRING: Color = (220, 224, 232)
GYRO: Color = (54, 64, 84)
GYRO_RING: Color = (140, 120, 255)
GYRO_ROTOR: Color = (214, 222, 240)


def lerp_color(a: Color, b: Color, t: float) -> Color:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def shade(color: Color, factor: float) -> Color:
    """Darken (factor < 1) or lighten toward white (factor > 1)."""
    if factor <= 1.0:
        return lerp_color((0, 0, 0), color, factor)
    return lerp_color(color, (255, 255, 255), factor - 1.0)


def gradient_at(stops: tuple[tuple[float, Color], ...], t: float) -> Color:
    """Colour at ``t`` along piecewise-linear ``stops`` (positions ascending in [0, 1])."""
    if t <= stops[0][0]:
        return stops[0][1]
    for (p0, c0), (p1, c1) in itertools.pairwise(stops):
        if t <= p1:
            return lerp_color(c0, c1, (t - p0) / max(1e-9, p1 - p0))
    return stops[-1][1]


def stress_color(stress: float, base: Color = BEAM) -> Color:
    """Beam colour from its load: normal colour, then yellow, then red near breaking."""
    if stress < 0.4:
        return base
    if stress < 0.75:
        return lerp_color(base, WARN, (stress - 0.4) / 0.35)
    return lerp_color(WARN, ERROR, (stress - 0.75) / 0.25)


def energy_color(fraction: float) -> Color:
    if fraction > 0.5:
        return lerp_color(WARN, OK, (fraction - 0.5) / 0.5)
    return lerp_color(ERROR, WARN, (fraction - 0.1) / 0.4)


# ---- fonts --------------------------------------------------------------------------------

_REGULAR = "Inter-Regular.ttf"
_SEMIBOLD = "Inter-SemiBold.ttf"
_DISPLAY = "InterDisplay-Bold.ttf"


_FONT_SPECS: dict[int, tuple[str, int, pygame.font.Font]] = {}
"""Every loaded font by id, with how it was made, so it can be re-made at another scale.
The font is kept here too, so its id is never reused."""


def _font(file: str, size: int) -> pygame.font.Font:
    """Load a bundled font, falling back to pygame's default if it is missing."""
    try:
        data = (resources.files("torque") / "assets" / "fonts" / file).read_bytes()
    except OSError:
        font = pygame.font.Font(None, round(size * 1.4))
    else:
        font = pygame.font.Font(io.BytesIO(data), size)
    _FONT_SPECS[id(font)] = (file, size, font)
    return font


_SCALED: dict[tuple[int, int], pygame.font.Font] = {}


def scaled_font(font: pygame.font.Font, scale: float) -> pygame.font.Font:
    """``font`` at ``scale`` times its size, for crisp text on high-DPI screens.

    Cached per original font object: fonts die with ``pygame.font.quit()``, and a new
    session's fonts are new objects, so a stale scaled font is never handed out."""
    spec = _FONT_SPECS.get(id(font))
    if spec is None or scale == 1.0:
        return font
    file, size, _ = spec
    key = (id(font), max(1, round(size * scale)))
    scaled = _SCALED.get(key)
    if scaled is None:
        scaled = _SCALED[key] = _font(file, key[1])
    return scaled


@dataclass(frozen=True)
class Fonts:
    small: pygame.font.Font
    normal: pygame.font.Font
    bold: pygame.font.Font
    label: pygame.font.Font
    large: pygame.font.Font
    title: pygame.font.Font
    huge: pygame.font.Font
    poster: pygame.font.Font

    @classmethod
    def load(cls) -> Fonts:
        return cls(
            small=_font(_REGULAR, 13),
            normal=_font(_REGULAR, 15),
            bold=_font(_SEMIBOLD, 15),
            label=_font(_SEMIBOLD, 11),
            large=_font(_SEMIBOLD, 20),
            title=_font(_DISPLAY, 26),
            huge=_font(_DISPLAY, 48),
            poster=_font(_DISPLAY, 68),
        )
