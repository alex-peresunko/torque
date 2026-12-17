"""Image bytes for the GPU atlas: premultiplied alpha, with or without a window."""

import pygame

from torque.game.render.gl.textures import premultiplied


def test_translucent_colour_is_multiplied_by_alpha() -> None:
    surface = pygame.Surface((2, 1), pygame.SRCALPHA)
    surface.fill((200, 100, 50, 128))
    assert premultiplied(surface)[:4] == bytes((100, 50, 25, 128))


def test_an_opaque_surface_works_without_a_display() -> None:
    surface = pygame.Surface((3, 2))
    surface.fill((10, 20, 30))
    assert premultiplied(surface) == bytes((10, 20, 30, 255)) * 6
