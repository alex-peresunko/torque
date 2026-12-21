"""The settings window through the real app, headless."""

from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from tests.integration.test_app_smoke import frame, key
from torque.app import App
from torque.game.editor import Tool
from torque.game.keymap import Action, tool_id
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene
from torque.game.ui.settings_panel import SettingsPanel, key_code


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[App]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    yield App()
    pygame.quit()


def _open(app: App) -> SettingsPanel:
    app.scene.handle_event(key(pygame.K_F2))
    frame(app)
    assert isinstance(app.scene, BuildScene | RunScene)
    panel = app.scene.modal
    assert isinstance(panel, SettingsPanel)
    return panel


def _mouse(panel: SettingsPanel, kind: int, pos: tuple[int, int]) -> None:
    panel.handle_event(pygame.event.Event(kind, pos=pos, button=1))


def _rebind(panel: SettingsPanel, binding_id: str, k: int) -> None:
    row = next(row for b, row in panel.rows if b.id == binding_id)
    _mouse(panel, pygame.MOUSEBUTTONDOWN, row.center)
    assert panel.waiting is not None
    panel.handle_event(key(k))
    assert panel.waiting is None


def test_everything_fits_in_the_smallest_window(app: App) -> None:
    panel = _open(app)
    display = app.config.display
    assert panel.rect.width <= display.min_width and panel.rect.height <= display.min_height
    for i, (_, row) in enumerate(panel.rows):
        assert panel.rect.contains(row)
        assert not row.colliderect(panel.reset_button.rect)
        assert row.collidelist([other for _, other in panel.rows[i + 1 :]]) == -1


def test_it_opens_over_the_gpu_window(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_window() -> tuple[int, int]:
        raise pygame.error("No open window")  # what pygame.display says with the GPU window

    monkeypatch.setattr(pygame.display, "get_window_size", no_window)
    _open(app).handle_event(key(pygame.K_ESCAPE))
    app.scene.handle_event(key(pygame.K_RETURN))
    assert isinstance(app.scene, RunScene)
    _open(app)


def test_default_keys_all_exist(app: App) -> None:
    assert all(key_code(app.ctx.keymap.key(b.id)) for b, _ in _open(app).rows)


def test_changed_keys_work_and_last(app: App) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    panel = _open(app)
    _rebind(panel, tool_id(Tool.BEAM), pygame.K_q)
    _rebind(panel, Action.THROTTLE_MODE, pygame.K_TAB)
    _rebind(panel, Action.ROCKET, pygame.K_F5)  # refused
    assert app.ctx.keymap.key(Action.ROCKET) == "SPACE"
    frame(app)
    panel.handle_event(key(pygame.K_ESCAPE))
    assert build.modal is None

    assert build.tool_buttons[Tool.BEAM].hotkey_hint == "Q"
    build.editor.tool = Tool.NODE
    build.handle_event(key(pygame.K_1))
    assert build.editor.tool == Tool.NODE
    build.handle_event(key(pygame.K_q))
    assert build.editor.tool.value == "beam"

    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    run.handle_event(key(pygame.K_m))
    assert not run._manual
    run.handle_event(key(pygame.K_TAB))
    assert run._manual

    panel = _open(app)  # the run waits while the settings are open
    before = run.session.time
    frame(app, 5)
    assert run.session.time == before
    _rebind(panel, Action.RESTART, pygame.K_q)
    assert run.result_buttons[0].hotkey_hint == "Q"

    assert App().ctx.keymap.changes == app.ctx.keymap.changes != {}
    _mouse(panel, pygame.MOUSEBUTTONDOWN, panel.reset_button.rect.center)
    assert App().ctx.keymap.changes == {}


def test_volume_and_mute_last(app: App) -> None:
    panel = _open(app)
    slider = panel.slider
    _mouse(panel, pygame.MOUSEBUTTONDOWN, slider.midleft)
    _mouse(panel, pygame.MOUSEMOTION, slider.center)
    _mouse(panel, pygame.MOUSEBUTTONUP, slider.center)
    assert app.ctx.audio.level == pytest.approx(0.5, abs=0.01)
    panel.handle_event(key(pygame.K_RIGHT))
    panel.handle_event(key(pygame.K_ESCAPE))
    app.scene.handle_event(key(pygame.K_v))
    again = App().ctx.audio
    assert again.muted and again.volume == 0.0
    assert again.level == pytest.approx(0.55, abs=0.01)
