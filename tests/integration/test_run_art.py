"""The run's decorations: they follow the vehicle and never touch the simulation."""

from collections.abc import Iterator

import numpy as np
import pygame
import pytest

from torque.config import Config
from torque.domain.persistence import load_builtin_designs
from torque.game.render.camera import Camera
from torque.game.render.canvas import WHITE, SurfaceCanvas
from torque.game.render.lamps import world_lamps
from torque.game.render.moods import MOODS
from torque.game.render.scarf import _LINK_M, Scarf
from torque.game.render.storm_fx import StormFx
from torque.physics.session import RunSession
from torque.physics.terrain import ZoneKind


@pytest.fixture(autouse=True)
def _pygame() -> Iterator[None]:
    pygame.init()
    yield
    pygame.quit()


def _session() -> RunSession:
    return RunSession(next(iter(load_builtin_designs())), 4242, Config())


def test_the_scarf_streams_behind_and_stays_whole() -> None:
    session = _session()
    scarf = Scarf(session.vehicle)
    for _ in range(300):
        session.step()
        scarf.update(1 / 120, session.vehicle)
    gaps = np.hypot(*np.diff(scarf.points, axis=0).T)
    assert np.all(np.abs(gaps - _LINK_M) < _LINK_M)
    assert session.speed > 1.0
    assert scarf.points[-1, 0] < scarf.points[0, 0]  # behind a car going right


def test_decorations_leave_the_simulation_alone() -> None:
    plain, decorated = _session(), _session()
    scarf = Scarf(decorated.vehicle)
    camera = Camera((0, 0, 640, 360), 60.0)
    storm = StormFx()
    for _ in range(240):
        plain.step()
        decorated.step()
        scarf.update(1 / 120, decorated.vehicle)
        world_lamps(decorated, camera, MOODS[ZoneKind.CAVE], storm)
    assert plain.vehicle.position == decorated.vehicle.position


def test_headlights_are_for_the_dark() -> None:
    session = _session()
    camera = Camera((0, 0, 640, 360), 60.0, center=session.vehicle.position)
    storm = StormFx()
    assert world_lamps(session, camera, MOODS[ZoneKind.HILLS], storm) == []
    assert len(world_lamps(session, camera, MOODS[ZoneKind.CAVE], storm)) >= 2


def test_the_software_canvas_tints_by_daylight() -> None:
    surface = pygame.Surface((20, 20))
    canvas = SurfaceCanvas(surface)
    canvas.set_light((128, 255, 0))
    canvas.fill_rect(pygame.Rect(0, 0, 10, 20), (200, 200, 200))
    with canvas.unlit():
        canvas.fill_rect(pygame.Rect(10, 0, 10, 20), (200, 200, 200))
    assert canvas._light[0] == (128, 255, 0)
    canvas.set_light()
    assert canvas._light[0] == WHITE
    assert surface.get_at((5, 5))[:3] == (100, 200, 0)
    assert surface.get_at((15, 5))[:3] == (200, 200, 200)
