"""Colours and fonts. Kept in one place so the look can be restyled easily."""

from __future__ import annotations

from dataclasses import dataclass

import pygame

Color = tuple[int, int, int]

SKY_TOP: Color = (126, 178, 222)
SKY_BOTTOM: Color = (214, 232, 244)
GROUND_FILL: Color = (112, 92, 70)
GROUND_EDGE: Color = (74, 130, 60)
MARKER: Color = (60, 60, 60)

BUILD_BG: Color = (34, 38, 46)
BUILD_GRID: Color = (48, 54, 64)
BUILD_AREA: Color = (42, 48, 58)
BUILD_AREA_EDGE: Color = (90, 100, 118)
GROUND_LINE: Color = (120, 170, 90)

PANEL: Color = (24, 27, 33)
PANEL_EDGE: Color = (64, 70, 82)
TEXT: Color = (230, 232, 236)
TEXT_DIM: Color = (150, 156, 168)
ACCENT: Color = (255, 196, 60)
OK: Color = (110, 200, 120)
WARN: Color = (240, 190, 70)
ERROR: Color = (235, 85, 75)

BEAM: Color = (200, 160, 90)
BEAM_BROKEN: Color = (110, 100, 90)
SPRING: Color = (120, 190, 230)
NODE: Color = (220, 220, 225)
NODE_EDGE: Color = (40, 40, 45)
BALLAST: Color = (90, 90, 100)
CORE: Color = (240, 120, 60)
WHEEL: Color = (45, 45, 50)
WHEEL_RIM: Color = (150, 150, 160)
MOTOR_HUB: Color = (255, 196, 60)
HIGHLIGHT: Color = (255, 255, 255)

BUTTON: Color = (48, 54, 66)
BUTTON_HOVER: Color = (66, 74, 90)
BUTTON_ACTIVE: Color = (200, 150, 50)


def lerp_color(a: Color, b: Color, t: float) -> Color:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def stress_color(stress: float) -> Color:
    """Beam colour from its load: normal colour, then yellow, then red near breaking."""
    if stress < 0.4:
        return BEAM
    if stress < 0.75:
        return lerp_color(BEAM, WARN, (stress - 0.4) / 0.35)
    return lerp_color(WARN, ERROR, (stress - 0.75) / 0.25)


@dataclass(frozen=True)
class Fonts:
    small: pygame.font.Font
    normal: pygame.font.Font
    large: pygame.font.Font
    huge: pygame.font.Font

    @classmethod
    def load(cls) -> Fonts:
        return cls(
            small=pygame.font.Font(None, 20),
            normal=pygame.font.Font(None, 26),
            large=pygame.font.Font(None, 36),
            huge=pygame.font.Font(None, 64),
        )
