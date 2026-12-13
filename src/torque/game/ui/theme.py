"""Colours and fonts. Kept in one place so the look can be restyled easily.

The palette is a "clean flat vector" style: warm-horizon sky, hazy parallax hills,
grass-capped soil, cool steel parts with amber accents and dark navy glass panels.
"""

from __future__ import annotations

import io
import itertools
from dataclasses import dataclass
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
CLOUD: Color = (250, 252, 255)
CLOUD_SHADE: Color = (222, 232, 244)

HILL_FAR: Color = (156, 186, 208)
HILL_MID: Color = (122, 164, 164)
HILL_NEAR: Color = (94, 142, 118)

GRASS: Color = (112, 176, 74)
GRASS_LIGHT: Color = (146, 202, 92)
GRASS_DARK: Color = (72, 128, 54)
TOPSOIL: Color = (132, 96, 64)
GROUND_FILL: Color = (104, 76, 54)
DEEP_SOIL: Color = (66, 49, 40)
PEBBLE: Color = (150, 128, 104)
PEBBLE_DARK: Color = (96, 78, 62)
GROUND_EDGE: Color = GRASS_DARK
MARKER: Color = (40, 48, 62)
FLAG: Color = (238, 90, 80)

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
CORE: Color = (244, 118, 56)
CORE_DARK: Color = (190, 78, 34)
VISOR: Color = (34, 52, 74)
VISOR_SHINE: Color = (150, 212, 244)
WHEEL: Color = (36, 38, 44)
WHEEL_TREAD: Color = (58, 62, 70)
WHEEL_RIM: Color = (172, 180, 194)
WHEEL_HUB: Color = (112, 120, 136)
MOTOR_HUB: Color = ACCENT
HIGHLIGHT: Color = (255, 255, 255)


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


def _font(file: str, size: int) -> pygame.font.Font:
    """Load a bundled font, falling back to pygame's default if it is missing."""
    try:
        data = (resources.files("torque") / "assets" / "fonts" / file).read_bytes()
    except OSError:
        return pygame.font.Font(None, round(size * 1.4))
    return pygame.font.Font(io.BytesIO(data), size)


@dataclass(frozen=True)
class Fonts:
    small: pygame.font.Font
    normal: pygame.font.Font
    bold: pygame.font.Font
    label: pygame.font.Font
    large: pygame.font.Font
    title: pygame.font.Font
    huge: pygame.font.Font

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
        )
