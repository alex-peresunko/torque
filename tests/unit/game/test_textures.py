"""Detail textures: centred on mid-grey and seamless when repeated."""

from collections.abc import Callable

import numpy as np
import pygame
import pytest

from torque.game.render import textures
from torque.game.render.canvas import SurfaceCanvas

ALL = [textures.soil, textures.grass, textures.grit, textures.rock, textures.crag, textures.haze]


@pytest.mark.parametrize("make", ALL)
def test_texture_averages_mid_grey_so_colours_keep_their_tone(
    make: Callable[[], pygame.Surface],
) -> None:
    grey = pygame.surfarray.array3d(make())
    assert grey.shape == (textures.SIZE, textures.SIZE, 3)
    assert abs(grey.mean() - 128) < 1.0
    assert grey.std() > 3  # it does carry detail


@pytest.mark.parametrize("make", ALL)
def test_texture_repeats_without_a_seam(make: Callable[[], pygame.Surface]) -> None:
    grey = pygame.surfarray.array3d(make())[:, :, 0].astype(float)
    for axis in (0, 1):
        inner = np.abs(np.diff(grey, axis=axis)).mean()
        across = np.abs(np.take(grey, 0, axis) - np.take(grey, -1, axis)).mean()
        assert across < inner * 1.6 + 1.0


def test_software_canvas_fills_a_pattern_with_its_flat_colour() -> None:
    surface = pygame.Surface((40, 40))
    SurfaceCanvas(surface).pattern(
        [(0, 0), (40, 0), (40, 40), (0, 40)], textures.soil(), (120, 90, 60), origin=(0, 0), tile=20
    )
    assert surface.get_at((20, 20))[:3] == (120, 90, 60)
