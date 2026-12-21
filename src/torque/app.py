"""Composition root: builds the context, owns the window and the main loop."""

from __future__ import annotations

from dataclasses import replace

import pygame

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
from torque.domain.settings import SettingsRepository
from torque.domain.sharing import Challenge
from torque.game.audio import synth
from torque.game.audio.mixer import Audio
from torque.game.display import SoftwareDisplay, open_display
from torque.game.keymap import Keymap
from torque.game.render.canvas import Canvas
from torque.game.scenes.base import GameContext, Scene
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene
from torque.game.ui.theme import Fonts

_MAX_FRAME_DT = 0.1


class App:
    def __init__(
        self,
        config: Config | None = None,
        catalog: Catalog = DEFAULT_CATALOG,
        *,
        software: bool = False,
    ) -> None:
        """``software`` skips the GPU renderer (ADR 0008); it is also used whenever
        OpenGL is unavailable."""
        self.config = config or Config()
        pygame.mixer.pre_init(frequency=synth.RATE, size=-16, channels=1, buffer=512)
        # the display first: on Windows its DPI settings must be made before video starts
        self.display = open_display(self.config.display, software=software)
        pygame.init()
        pygame.display.set_caption(self.config.display.title)
        data_dir = default_data_dir()
        settings = SettingsRepository(data_dir / "settings.json")
        chosen = settings.settings
        audio = self.config.audio
        audio = replace(
            audio,
            enabled=audio.enabled and not chosen.muted,
            volume=audio.volume if chosen.volume is None else chosen.volume,
        )
        builtin = tuple(load_builtin_designs())
        self.ctx = GameContext(
            config=self.config,
            catalog=catalog,
            fonts=Fonts.load(),
            designs=DesignRepository(data_dir / "designs"),
            scores=ScoreRepository(data_dir / "scores.json"),
            builtin_designs=builtin,
            audio=Audio(audio),
            profile=ProfileRepository(data_dir / "profile.json"),
            settings=settings,
            keymap=Keymap(chosen.keys),
        )
        first = builtin[0].model_copy(deep=True) if builtin else VehicleDesign()
        self.build_scene = BuildScene(self.ctx, self, first)
        self.scene: Scene = self.build_scene
        self.running = False

    @property
    def canvas(self) -> Canvas:
        """What the scenes draw on this frame."""
        return self.display.canvas

    @property
    def screen(self) -> pygame.Surface:
        """The software window's surface (tests and ``--software`` only)."""
        assert isinstance(self.display, SoftwareDisplay), "the GPU window has no surface"
        return self.display.screen

    # ---- Navigator -----------------------------------------------------------------------

    def open_build(self) -> None:
        self.scene = self.build_scene
        self.scene.resize(self.display.size)
        self.scene.on_enter()

    def open_run(
        self, design: VehicleDesign, seed: int, challenge: Challenge | None = None
    ) -> None:
        self.scene = RunScene(self.ctx, self, design, seed, challenge)
        self.scene.resize(self.display.size)
        self.scene.on_enter()

    def handle_resize(self) -> None:
        """The window changed size (or moved to a screen of another density): relayout."""
        self.scene.resize(self.display.handle_resize())

    def quit(self) -> None:
        self.running = False

    def request_close(self) -> None:
        """The window's close button: ask first if the vehicle has unsaved changes."""
        if self.build_scene.has_unsaved_changes:
            self.scene.confirm_quit()
        else:
            self.quit()

    # ---- loop ----------------------------------------------------------------------------

    def run(self, max_frames: int | None = None) -> None:
        self.running = True
        frames = 0
        try:
            while self.running:
                dt = min(_MAX_FRAME_DT, self.display.tick())
                scene = self.scene
                for event in pygame.event.get():
                    if event.type in (pygame.QUIT, pygame.WINDOWCLOSE):
                        self.request_close()
                    elif self.display.is_resize(event):
                        self.handle_resize()
                    else:
                        self.scene.handle_event(event)
                self.scene.update(dt)
                self.display.begin_frame()
                self.scene.draw(self.canvas)
                self.display.present()
                if self.scene is not scene:
                    # a new scene's first frame builds its art: not time the game lived through
                    self.display.restart_timing()
                frames += 1
                if max_frames is not None and frames >= max_frames:
                    self.running = False
        finally:
            pygame.quit()
