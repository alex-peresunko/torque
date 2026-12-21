"""Share codes, challenges and ghosts through the real app, headless."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pygame
import pytest

from tests.integration.test_app_smoke import frame, key
from torque.app import App
from torque.domain.daily import daily_seed
from torque.domain.sharing import (
    decode_challenge,
    decode_design,
    encode_challenge,
    encode_design,
)
from torque.game.scenes import build_scene, run_scene
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene

CTRL = pygame.KMOD_CTRL


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[App]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    application = App()
    yield application
    pygame.quit()


@pytest.fixture
def board(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A fake clipboard: the last item is its content."""
    items: list[str] = []

    def copy(text: str) -> bool:
        items.append(text)
        return True

    for module in (build_scene, run_scene):
        monkeypatch.setattr(module, "copy_text", copy)
    monkeypatch.setattr(build_scene, "paste_text", lambda: items[-1] if items else None)
    return items


def _build(app: App) -> BuildScene:
    assert isinstance(app.scene, BuildScene)
    return app.scene


def _finish_run(app: App, frames: int = 240) -> RunScene:
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, frames)
    run.session.abort()
    frame(app)
    assert run.session.is_over
    return run


def test_vehicle_code_copies_and_imports_under_a_free_name(app: App, board: list[str]) -> None:
    build = _build(app)
    name = build.editor.design.name
    build.handle_event(key(pygame.K_c, CTRL))
    assert decode_design(board[-1]) == build.editor.design

    build.handle_event(key(pygame.K_v, CTRL))
    build.handle_event(key(pygame.K_v, CTRL))
    assert build.editor.design.name == f"{name} (2)"
    assert len(app.ctx.designs.list_names()) == 2
    frame(app)


def test_garbage_on_the_clipboard_is_reported(app: App, board: list[str]) -> None:
    build = _build(app)
    board.append("hello there")
    build.handle_event(key(pygame.K_v, CTRL))
    assert build.status is not None
    assert "TQV1" in build.status[0]


def test_share_a_run_then_race_it_as_a_ghost(app: App, board: list[str]) -> None:
    build = _build(app)
    build.handle_event(key(pygame.K_RETURN))
    run = _finish_run(app)
    claimed = run.session.result
    assert claimed is not None

    # first share asks for a nickname
    run.handle_event(key(pygame.K_c))
    assert run.modal is not None
    run.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="alice"))
    run.handle_event(key(pygame.K_RETURN))
    assert run.modal is None
    challenge = decode_challenge(board[-1])
    assert challenge.nickname == "alice"
    assert challenge.distance_m == claimed.distance_m
    frame(app)

    # a friend pastes it: their track, verified, then raced with a ghost
    run.handle_event(key(pygame.K_ESCAPE))
    build = _build(app)
    build.handle_event(key(pygame.K_r))
    build.handle_event(key(pygame.K_v, CTRL))
    assert build.challenge == challenge
    assert build.challenge_verified
    assert build.seed == challenge.seed
    frame(app)
    build.handle_event(key(pygame.K_RETURN))
    race = app.scene
    assert isinstance(race, RunScene)
    assert race.ghost is not None
    frame(app, 60)
    assert race.ghost.session.distance > 0.5
    rival = race._rival()
    assert rival is not None
    assert rival.name == "alice"

    # changing the track drops the challenge
    race.handle_event(key(pygame.K_ESCAPE))
    build.handle_event(key(pygame.K_RIGHTBRACKET))
    assert build.challenge is None


def test_tampered_challenge_is_marked_unverified(app: App, board: list[str]) -> None:
    build = _build(app)
    build.handle_event(key(pygame.K_RETURN))
    run = _finish_run(app, 120)
    app.ctx.profile.set_nickname("bob")
    honest = run.make_challenge()
    board.append(encode_challenge(honest.model_copy(update={"distance_m": 9999.0})))
    run.handle_event(key(pygame.K_ESCAPE))
    build.handle_event(key(pygame.K_v, CTRL))
    assert build.challenge is not None
    assert not build.challenge_verified


def test_a_challenge_from_another_version_says_so(app: App, board: list[str]) -> None:
    build = _build(app)
    build.handle_event(key(pygame.K_RETURN))
    run = _finish_run(app, 60)
    app.ctx.profile.set_nickname("bob")
    old = run.make_challenge()
    assert old.same_physics
    changed = {"game_version": "0.1.0", "distance_m": old.distance_m + 50.0}
    board.append(encode_challenge(old.model_copy(update=changed)))
    run.handle_event(key(pygame.K_ESCAPE))
    build.handle_event(key(pygame.K_v, CTRL))
    assert build.status is not None and "another version" in build.status[0]
    frame(app)


def test_take_their_vehicle_and_daily_seed(app: App, board: list[str]) -> None:
    build = _build(app)
    build.handle_event(key(pygame.K_d))
    assert build.seed == daily_seed(datetime.now(UTC).date())
    frame(app)
    board.append(encode_design(build.editor.design.model_copy(update={"name": "theirs"})))
    build.handle_event(key(pygame.K_v, CTRL))
    assert build.editor.design.name == "theirs"
