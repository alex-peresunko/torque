"""Scenery blending, sprites and the backdrop drawn into an offscreen surface."""

from collections.abc import Iterator

import pygame
import pytest

from torque.config import TerrainConfig
from torque.game.render.backdrop import (
    SCENERY,
    Backdrop,
    anchored_columns,
    scenery_at,
    tree_sprite,
)
from torque.game.render.camera import Camera
from torque.game.render.canvas import SurfaceCanvas
from torque.game.render.ground import _GRASS_M, _cap_edge
from torque.game.ui import theme
from torque.physics.terrain import TerrainGenerator


@pytest.fixture(autouse=True)
def _pygame() -> Iterator[None]:
    pygame.init()
    yield
    pygame.quit()


def test_scenery_is_the_zones_own_away_from_its_edges() -> None:
    gen = TerrainGenerator(7, TerrainConfig())
    zone = gen.plan.zone(2)
    mid = (zone.start + zone.end) / 2
    blended, previous = scenery_at(gen, mid)
    assert blended is SCENERY[zone.kind]
    assert previous is SCENERY[zone.kind]


def test_scenery_fades_across_a_zone_boundary() -> None:
    gen = TerrainGenerator(7, TerrainConfig())
    zone = next(
        z
        for z in (gen.plan.zone(i) for i in range(1, 12))
        if z.kind is not gen.plan.zone(z.index - 1).kind
    )
    before = gen.plan.zone(zone.index - 1)
    blended, previous = scenery_at(gen, zone.start)
    assert previous is SCENERY[before.kind]
    a, b = SCENERY[before.kind].hill_near, SCENERY[zone.kind].hill_near
    for channel in range(3):
        lo, hi = sorted((a[channel], b[channel]))
        assert lo <= blended.hill_near[channel] <= hi


@pytest.mark.parametrize("flora", list(theme.Flora))
def test_tree_sprites_are_cached_grey_masks(flora: theme.Flora) -> None:
    leaves, wood = tree_sprite(flora, 30)
    assert (leaves, wood) == tree_sprite(flora, 30)
    assert leaves.get_height() == 30 and wood.get_size() == leaves.get_size()
    w, h = leaves.get_size()
    assert leaves.get_at((0, 0)).a == 0  # transparent corner
    inked = [leaves.get_at((x, y)) for x in range(w) for y in range(h)]
    assert any(c.a > 200 for c in inked)
    assert all(c.r == c.g == c.b for c in inked if c.a == 255)  # grey: tinted when drawn


def test_backdrop_draws_every_scenery() -> None:
    surface = pygame.Surface((640, 360))
    backdrop = Backdrop((640, 360), seed=3)
    camera = Camera((0, 0, 640, 360), 60.0, center=(120.0, 2.0))
    backdrop.update(0.5)
    for scenery in SCENERY.values():
        backdrop.draw(SurfaceCanvas(surface), camera, scenery, theme.MEADOW_SCENERY)
    assert surface.get_at((10, 10)) != surface.get_at((10, 350))


def test_grass_cap_hangs_in_lobes_below_the_surface() -> None:
    edge = _cap_edge([(0.0, 0.0), (2.0, 0.0)], grassy=True)
    depths = [d for _, _, d in edge]
    assert min(depths) == pytest.approx(_GRASS_M, abs=1e-6)
    assert max(depths) > _GRASS_M * 1.2
    assert edge[0][0] == 0.0 and edge[-1][0] == 2.0


def test_ridge_samples_move_rigidly_with_the_layer() -> None:
    a = anchored_columns(100.0, 640)
    b = anchored_columns(103.5, 640)
    shared = set(a) & set(b)
    assert len(shared) > len(a) - 3  # the same layer-space points, just scrolled
    assert a[0] - 100.0 <= 0 and a[-1] - 100.0 >= 640
    tips = anchored_columns(0.0, 640, extra=(123.4, 5_000.0))
    assert 123.4 in tips and 5_000.0 not in tips
    assert tips == sorted(tips)
