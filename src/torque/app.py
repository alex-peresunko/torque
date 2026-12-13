"""Composition root: builds the context, owns the window and the main loop."""

from __future__ import annotations

import os

import pygame

from torque import __version__
from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.domain.persistence import (
    DesignRepository,
    ProfileRepository,
    ScoreRepository,
    default_data_dir,
    load_builtin_designs,
)
from torque.domain.sharing import Challenge
from torque.game.audio import synth
from torque.game.audio.mixer import Audio
from torque.game.scenes.base import GameContext, Scene
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene
from torque.game.ui.theme import Fonts
from torque.net.leaderboard import Leaderboard, LeaderboardClient

_MAX_FRAME_DT = 0.1


class App:
    def __init__(self, config: Config | None = None, catalog: Catalog = DEFAULT_CATALOG) -> None:
        self.config = config or Config()
        display = self.config.display
        pygame.mixer.pre_init(frequency=synth.RATE, size=-16, channels=1, buffer=512)
        pygame.init()
        pygame.display.set_caption(display.title)
        flags = pygame.RESIZABLE if display.resizable else 0
        self.screen = pygame.display.set_mode((display.width, display.height), flags)
        self.clock = pygame.time.Clock()
        data_dir = default_data_dir()
        builtin = tuple(load_builtin_designs())
        self.ctx = GameContext(
            config=self.config,
            catalog=catalog,
            fonts=Fonts.load(),
            designs=DesignRepository(data_dir / "designs"),
            scores=ScoreRepository(data_dir / "scores.json"),
            builtin_designs=builtin,
            audio=Audio(self.config.audio),
            profile=ProfileRepository(data_dir / "profile.json"),
            leaderboard=Leaderboard(self._leaderboard_client()),
        )
        first = builtin[0].model_copy(deep=True) if builtin else VehicleDesign()
        self.build_scene = BuildScene(self.ctx, self, first)
        self.scene: Scene = self.build_scene
        self.running = False

    def _leaderboard_client(self) -> LeaderboardClient | None:
        url = os.environ.get("TORQUE_LEADERBOARD_URL", self.config.leaderboard.url).strip()
        if not url:
            return None
        try:
            return LeaderboardClient(url, user_agent=f"torque/{__version__}")
        except ValueError:
            return None

    # ---- Navigator -----------------------------------------------------------------------

    def open_build(self) -> None:
        self.scene = self.build_scene
        self.scene.resize(self.screen.get_size())
        self.scene.on_enter()

    def open_run(
        self, design: VehicleDesign, seed: int, challenge: Challenge | None = None
    ) -> None:
        self.scene = RunScene(self.ctx, self, design, seed, challenge)
        self.scene.resize(self.screen.get_size())
        self.scene.on_enter()

    def handle_resize(self) -> None:
        """The window changed size: pick up the new display surface and relayout.

        Windows smaller than the layout's minimum are snapped back up to it."""
        display = self.config.display
        surface = pygame.display.get_surface()
        assert surface is not None, "the display is open"
        w, h = surface.get_size()
        size = (max(w, display.min_width), max(h, display.min_height))
        if size != (w, h):
            surface = pygame.display.set_mode(size, pygame.RESIZABLE)
        self.screen = surface
        self.scene.resize(size)

    def quit(self) -> None:
        self.running = False

    # ---- loop ----------------------------------------------------------------------------

    def run(self, max_frames: int | None = None) -> None:
        self.running = True
        frames = 0
        try:
            while self.running:
                dt = min(_MAX_FRAME_DT, self.clock.tick(self.config.display.fps) / 1000.0)
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        self.quit()
                    elif event.type == pygame.VIDEORESIZE:
                        self.handle_resize()
                    else:
                        self.scene.handle_event(event)
                self.scene.update(dt)
                self.scene.draw(self.screen)
                pygame.display.flip()
                frames += 1
                if max_frames is not None and frames >= max_frames:
                    self.running = False
        finally:
            self.ctx.leaderboard.close()
            pygame.quit()
