"""The online leaderboard through the real app, headless, with an in-memory fake server."""

import time
from collections.abc import Iterator
from pathlib import Path

import pygame
import pytest

from tests.integration.test_app_smoke import frame, key
from torque.app import App
from torque.domain.sharing import Challenge
from torque.game.scenes import run_scene
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene
from torque.game.ui.leaderboard_view import LeaderboardView
from torque.net.leaderboard import BoardEntry, LeaderboardClient, LeaderboardError, SubmitReceipt


class FakeServer:
    def __init__(self) -> None:
        self.runs: dict[tuple[int, str], Challenge] = {}
        self.tokens: dict[str, str] = {}

    def submit(self, token: str, c: Challenge) -> SubmitReceipt:
        owner = self.tokens.setdefault(c.nickname.lower(), token)
        if owner != token:
            raise LeaderboardError(f'the nickname "{c.nickname}" is taken', 403)
        key_ = (c.seed, c.nickname.lower())
        old = self.runs.get(key_)
        stored = old is None or c.distance_m > old.distance_m
        if stored:
            self.runs[key_] = c
        best = self.runs[key_].distance_m
        rank = 1 + sum(1 for (s, _), r in self.runs.items() if s == c.seed and r.distance_m > best)
        return SubmitReceipt(stored, best, rank)

    def board(self, seed: int, limit: int = 20) -> list[BoardEntry]:
        runs = sorted(
            (r for (s, _), r in self.runs.items() if s == seed), key=lambda r: -r.distance_m
        )
        return [
            BoardEntry(i + 1, r.nickname, r.distance_m, r.time_s, r.game_version)
            for i, r in enumerate(runs[:limit])
        ]

    def challenge(self, seed: int, nickname: str) -> Challenge:
        run = self.runs.get((seed, nickname.lower()))
        if run is None:
            raise LeaderboardError("no such result", 404)
        return run


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> FakeServer:
    fake = FakeServer()
    monkeypatch.setattr(LeaderboardClient, "submit", lambda _self, *a: fake.submit(*a))
    monkeypatch.setattr(LeaderboardClient, "board", lambda _self, *a: fake.board(*a))
    monkeypatch.setattr(LeaderboardClient, "challenge", lambda _self, *a: fake.challenge(*a))
    return fake


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, server: FakeServer) -> Iterator[App]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    monkeypatch.setenv("TORQUE_LEADERBOARD_URL", "http://leaderboard.invalid")
    application = App()
    yield application
    application.ctx.leaderboard.close()
    pygame.quit()


def frames_until(app: App, condition: object, timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition() and time.monotonic() < deadline:  # type: ignore[operator]
        frame(app)
        time.sleep(0.005)
    assert condition(), "timed out"  # type: ignore[operator]


def _finish_run(app: App, frames: int) -> RunScene:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_RETURN))
    run = app.scene
    assert isinstance(run, RunScene)
    frame(app, frames)
    run.session.abort()
    frame(app)
    return run


def test_new_best_is_posted_and_ranked(app: App, server: FakeServer) -> None:
    app.ctx.profile.set_nickname("alice")
    run = _finish_run(app, 200)
    assert run.new_best
    frames_until(app, lambda: run.online is not None and "#1" in run.online[0])
    assert len(server.runs) == 1

    # a worse retry is not a new best, so nothing is posted
    run.handle_event(key(pygame.K_r))
    frame(app, 30)
    run.session.abort()
    frame(app, 3)
    assert not run.new_best
    assert run.online is None


def test_without_a_nickname_nothing_is_posted_until_one_is_chosen(
    app: App, server: FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_scene, "copy_text", lambda _t: True)
    run = _finish_run(app, 120)
    assert run.online is not None
    assert "nickname" in run.online[0]
    assert server.runs == {}
    run.handle_event(key(pygame.K_c))
    run.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="bob"))
    run.handle_event(key(pygame.K_RETURN))
    frames_until(app, lambda: len(server.runs) == 1)


def test_board_lists_runs_and_picking_one_races_its_ghost(app: App, server: FakeServer) -> None:
    app.ctx.profile.set_nickname("alice")
    run = _finish_run(app, 240)
    frames_until(app, lambda: len(server.runs) == 1)
    run.handle_event(key(pygame.K_ESCAPE))

    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_b))
    view = build.modal
    assert isinstance(view, LeaderboardView)
    frames_until(app, lambda: view.entries is not None)
    assert view.entries is not None
    assert [e.nickname for e in view.entries] == ["alice"]

    view.handle_event(key(pygame.K_RETURN))
    frames_until(app, lambda: build.challenge is not None)
    assert build.modal is None
    assert build.challenge_verified
    build.handle_event(key(pygame.K_RETURN))
    race = app.scene
    assert isinstance(race, RunScene)
    assert race.ghost is not None


def test_board_shows_errors_and_missing_runs(app: App, server: FakeServer) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    build.handle_event(key(pygame.K_b))
    view = build.modal
    assert isinstance(view, LeaderboardView)
    frames_until(app, lambda: view.entries is not None)
    assert view.message is not None
    assert "first" in view.message
    build._race_entry(BoardEntry(1, "ghost", 10.0, 5.0, ""))
    frames_until(app, lambda: view.message == "No such result")
    view.handle_event(key(pygame.K_ESCAPE))
    assert build.modal is None


def test_board_key_without_a_server_explains_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    monkeypatch.delenv("TORQUE_LEADERBOARD_URL", raising=False)
    application = App()
    try:
        build = application.scene
        assert isinstance(build, BuildScene)
        build.handle_event(key(pygame.K_b))
        assert build.modal is None
        assert build.status is not None
        assert "TORQUE_LEADERBOARD_URL" in build.status[0]
    finally:
        pygame.quit()
