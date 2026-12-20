"""The window icon: the amber gear on a dark tile, with see-through corners."""

import pygame

from torque.game.ui import theme
from torque.game.ui.window_icon import ICON_SIZE, make_window_icon


def test_icon_is_a_square_gear_on_a_dark_tile() -> None:
    icon = make_window_icon()
    assert icon.get_size() == (ICON_SIZE, ICON_SIZE)
    assert icon.get_at((0, 0)).a == 0  # rounded corner
    mid = ICON_SIZE // 2
    hub = icon.get_at((mid, mid))
    assert (hub.r, hub.g, hub.b) == theme.ACCENT
    tile = icon.get_at((ICON_SIZE // 16, mid))
    assert tile.a == 255 and max(tile.r, tile.g, tile.b) < 60


def test_icon_scales_down() -> None:
    assert make_window_icon(32).get_size() == (32, 32)


def test_icon_is_drawn_without_a_window() -> None:
    pygame.display.quit()  # set before the window opens, so no display may be needed
    assert make_window_icon(16).get_size() == (16, 16)
