"""Drive the real pygame app headless with synthetic events."""

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from torque.app import App
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[App]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    application = App()
    yield application
    pygame.quit()


def key(k: int, mod: int = 0) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=mod, unicode="")


def frame(app: App, n: int = 1) -> None:
    for _ in range(n):
        app.scene.update(1 / 60)
        app.scene.draw(app.screen)


def test_build_edit_run_and_back(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    nodes_before = len(build.editor.design.nodes)

    build.handle_event(key(pygame.K_3))  # node tool
    sx, sy = build.camera.world_to_screen(3.0, 3.0)
    for etype in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
        build.handle_event(pygame.event.Event(etype, pos=(sx, sy), button=1))
    assert len(build.editor.design.nodes) == nodes_before + 1
    frame(app)

    # a disconnected node blocks the run
    build.handle_event(key(pygame.K_RETURN))
    assert app.scene is build
    build.handle_event(key(pygame.K_z, pygame.KMOD_CTRL))
    assert len(build.editor.design.nodes) == nodes_before

    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, 120)
    assert run.session.distance > 1.0
    run.handle_event(key(pygame.K_m))
    frame(app, 5)
    run.handle_event(key(pygame.K_r))
    assert run.session.time < 0.2
    run.handle_event(key(pygame.K_ESCAPE))
    assert app.scene is build


def test_save_and_load_through_modals(app: App, tmp_path: Path) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_s, pygame.KMOD_CTRL))
    assert build.modal is not None
    for _ in range(len(build.editor.design.name)):
        build.handle_event(key(pygame.K_BACKSPACE))
    build.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="mine"))
    frame(app)
    build.handle_event(key(pygame.K_RETURN))
    assert build.modal is None
    assert (tmp_path / "designs" / "mine.json").exists()

    build.handle_event(key(pygame.K_n, pygame.KMOD_CTRL))
    assert len(build.editor.design.nodes) == 1
    build.handle_event(key(pygame.K_o, pygame.KMOD_CTRL))
    frame(app)
    picker = build.modal
    assert picker is not None
    build.handle_event(key(pygame.K_DOWN))  # [starter] buggy -> mine
    build.handle_event(key(pygame.K_RETURN))
    assert build.editor.design.name == "mine"


def test_app_loop_runs_frames(app: App) -> None:
    app.run(max_frames=3)
    assert not app.running
