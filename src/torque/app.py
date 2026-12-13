"""Composition root: builds the context, owns the window and the main loop."""

from __future__ import annotations

import pygame

from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.domain.persistence import (
    DesignRepository,
    ScoreRepository,
    default_data_dir,
    load_builtin_designs,
)
from torque.game.scenes.base import GameContext, Scene
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene
from torque.game.ui.theme import Fonts

_MAX_FRAME_DT = 0.1


class App:
    def __init__(self, config: Config | None = None, catalog: Catalog = DEFAULT_CATALOG) -> None:
        self.config = config or Config()
        display = self.config.display
        pygame.init()
        pygame.display.set_caption(display.title)
        self.screen = pygame.display.set_mode((display.width, display.height))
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
        )
        first = builtin[0].model_copy(deep=True) if builtin else VehicleDesign()
        self.build_scene = BuildScene(self.ctx, self, first)
        self.scene: Scene = self.build_scene
        self.running = False

    # ---- Navigator -----------------------------------------------------------------------

    def open_build(self) -> None:
        self.scene = self.build_scene
        self.scene.on_enter()

    def open_run(self, design: VehicleDesign, seed: int) -> None:
        self.scene = RunScene(self.ctx, self, design, seed)
        self.scene.on_enter()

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
                    else:
                        self.scene.handle_event(event)
                self.scene.update(dt)
                self.scene.draw(self.screen)
                pygame.display.flip()
                frames += 1
                if max_frames is not None and frames >= max_frames:
                    self.running = False
        finally:
            pygame.quit()
