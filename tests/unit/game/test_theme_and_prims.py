from collections.abc import Iterator
from importlib import resources

import pygame
import pytest

from torque.game.render import prims
from torque.game.ui import theme


@pytest.fixture(autouse=True)
def _pygame() -> Iterator[None]:
    pygame.font.init()
    yield
    pygame.font.quit()


def test_bundled_fonts_are_packaged() -> None:
    fonts_dir = resources.files("torque") / "assets" / "fonts"
    names = {entry.name for entry in fonts_dir.iterdir()}
    assert {"Inter-Regular.ttf", "Inter-SemiBold.ttf", "InterDisplay-Bold.ttf", "OFL.txt"} <= names


def test_fonts_load_and_scale_up() -> None:
    fonts = theme.Fonts.load()
    heights = [f.get_height() for f in (fonts.small, fonts.normal, fonts.large, fonts.huge)]
    assert heights == sorted(heights)
    assert fonts.normal.size("Torque")[0] > 0


def test_gradient_at_hits_stops_and_interpolates() -> None:
    stops = ((0.0, (0, 0, 0)), (1.0, (200, 100, 0)))
    assert theme.gradient_at(stops, 0.0) == (0, 0, 0)
    assert theme.gradient_at(stops, 1.0) == (200, 100, 0)
    assert theme.gradient_at(stops, 0.5) == (100, 50, 0)
    assert theme.gradient_at(stops, 2.0) == (200, 100, 0)


def test_shade_darkens_and_lightens() -> None:
    assert theme.shade((100, 100, 100), 0.5) == (50, 50, 50)
    assert theme.shade((100, 100, 100), 2.0) == (255, 255, 255)


def test_rounded_rect_is_cached_and_transparent_in_corners() -> None:
    a = prims.rounded_rect_surface((60, 30), 10, (10, 20, 30, 200))
    b = prims.rounded_rect_surface((60, 30), 10, (10, 20, 30, 200))
    assert a is b
    assert a.get_size() == (60, 30)
    assert a.get_at((0, 0)).a == 0
    assert abs(a.get_at((30, 15)).a - 200) <= 3  # smoothscale rounding


def test_shadow_is_larger_than_its_rect() -> None:
    shadow = prims.shadow_surface((100, 50), 8, 12, 100)
    assert shadow.get_size() == (124, 74)
    assert shadow.get_at((0, 0)).a < shadow.get_at((62, 37)).a


def test_quad_has_requested_width() -> None:
    corners = prims.quad((0.0, 0.0), (10.0, 0.0), 4.0)
    ys = sorted({round(y) for _, y in corners})
    assert ys == [-2, 2]


def test_rotated_respects_y_up_angles() -> None:
    x, y = prims.rotated((0.0, 0.0), (10.0, 0.0), 1.5707963)
    # a quarter turn counter-clockwise in world space points up on screen (negative y)
    assert round(x) == 0
    assert round(y) == -10


def test_shapes_far_off_screen_are_skipped_or_clipped() -> None:
    surface = pygame.Surface((200, 100), pygame.SRCALPHA)
    far = (5e7, -3e7)
    prims.circle(surface, far, 10, (255, 0, 0))
    prims.ring(surface, far, 10, (255, 0, 0))
    prims.line(surface, (50, 50), far, 6, (255, 0, 0))
    prims.line(surface, (50, 50), far, 1, (255, 0, 0))
    prims.polygon(surface, [(10, 10), far, (40, 80)], (255, 0, 0))
    prims.polyline(surface, [(0, 0), far, (100, 50)], 4, (255, 0, 0))
    assert surface.get_at((50, 50)).r == 255  # the visible end was still drawn


def test_clip_segment() -> None:
    box = (0.0, 0.0, 10.0, 10.0)
    assert prims.clip_segment((-5, 5), (15, 5), box) == ((0, 5), (10, 5))
    assert prims.clip_segment((-5, -5), (-1, -1), box) is None
    assert prims.clip_segment((2, 2), (3, 3), box) == ((2, 2), (3, 3))
