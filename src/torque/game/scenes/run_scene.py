"""Run mode: simulate the vehicle over the terrain, follow it with the camera, show results."""

from __future__ import annotations

import pygame

from torque.domain.design import VehicleDesign
from torque.game.audio.run_sounds import RunSounds
from torque.game.render import prims
from torque.game.render.backdrop import Backdrop
from torque.game.render.camera import Camera
from torque.game.render.draw import (
    draw_distance_markers,
    draw_terrain,
    draw_vehicle,
    draw_zone_signs,
)
from torque.game.render.hud import (
    draw_hud,
    draw_results,
    draw_zone_banner,
    frozen_backdrop,
    results_buttons,
    results_card,
)
from torque.game.scenes.base import GameContext, Navigator, Scene
from torque.game.ui.widgets import Button
from torque.physics.session import FixedStepper, RunSession, ThrottleMode

_LOOK_AHEAD_M = 3.0
_VIEW_MARGIN = 0.3
"""The driver never gets closer to a screen edge than this fraction of the half-view."""


class RunScene(Scene):
    def __init__(self, ctx: GameContext, nav: Navigator, design: VehicleDesign, seed: int) -> None:
        super().__init__(ctx, nav)
        self.design = design.model_copy(deep=True)
        self.seed = seed
        display = ctx.config.display
        size = (display.width, display.height)
        self.backdrop = Backdrop(size, seed)
        self.camera = Camera((0, 0, *size), display.pixels_per_metre)
        self._manual = False
        self._results_bg: pygame.Surface | None = None
        retry, build = results_buttons(results_card(size))
        self.result_buttons = [
            Button(retry, "Retry", self._start, hotkey_hint="R", primary=True),
            Button(build, "Build", self.nav.open_build, centered=True),
        ]
        self._start()

    def resize(self, size: tuple[int, int]) -> None:
        if size == self.backdrop.size:
            return
        backdrop = Backdrop(size, self.seed)
        backdrop.time = self.backdrop.time
        self.backdrop = backdrop
        self.camera.viewport = (0, 0, *size)
        retry, build = results_buttons(results_card(size))
        self.result_buttons[0].rect, self.result_buttons[1].rect = retry, build
        self._results_bg = None  # re-captured at the new size

    def _start(self) -> None:
        cfg = self.ctx.config
        self.session = RunSession(self.design, self.seed, cfg, self.ctx.catalog)
        self.sounds = RunSounds(self.ctx.audio, self.session)
        if self._manual:
            self.session.toggle_throttle_mode()
        self.stepper = FixedStepper(cfg.physics.dt, cfg.physics.max_substeps)
        x, y = self.session.vehicle.position
        self.camera.cx, self.camera.cy = x + _LOOK_AHEAD_M, y
        self.start_x = x
        best = self.ctx.scores.best(self.design.name, self.seed)
        self.best_m = best.distance_m if best else None
        self.recorded = False
        self.new_best = False
        self._results_bg = None
        self.zone = self.session.terrain.generator.zone_at(x)
        self.zone_age = 99.0

    # ---- events --------------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        if self.session.is_over and event.type == pygame.MOUSEBUTTONDOWN:
            for button in self.result_buttons:
                if button.handle_event(event):
                    return
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_b):
                self.nav.open_build()
            elif event.key == pygame.K_r or (event.key == pygame.K_SPACE and self.session.is_over):
                self._start()
            elif event.key == pygame.K_m and not self.session.is_over:
                mode = self.session.toggle_throttle_mode()
                self._manual = mode is ThrottleMode.MANUAL
            elif event.key == pygame.K_w:
                self.session.toggle_actuators()
            elif event.key == pygame.K_v:
                self.ctx.audio.toggle_mute()
        elif event.type == pygame.MOUSEWHEEL:
            self.camera.zoom(1.1**event.y)

    def update(self, dt: float) -> None:
        keys = pygame.key.get_pressed()
        forward = keys[pygame.K_d] or keys[pygame.K_RIGHT]
        backward = keys[pygame.K_a] or keys[pygame.K_LEFT]
        self.session.set_manual_throttle(float(forward) - float(backward))
        self.session.set_thrust(bool(keys[pygame.K_SPACE]))

        self.backdrop.update(dt)
        for _ in range(self.stepper.consume(dt)):
            self.session.step()

        x, y = self.session.vehicle.position
        self.camera.follow((x + _LOOK_AHEAD_M, y + 0.5), dt, velocity=self.session.vehicle.velocity)
        self.camera.keep_in_view((x, y), margin=_VIEW_MARGIN)

        zone = self.session.terrain.generator.zone_at(self.session.vehicle.position[0])
        if zone.index > self.zone.index:
            self.zone = zone
            self.zone_age = 0.0
            self.sounds.zone_entered()
        self.zone_age += dt

        result = self.session.result
        if result is not None and not self.recorded:
            self.recorded = True
            self.new_best = self.ctx.scores.record(
                self.design.name, self.seed, result.distance_m, result.time_s
            )
            if self.new_best:
                self.best_m = result.distance_m
                self.sounds.new_best()
        self.sounds.update(dt)

    def draw(self, surface: pygame.Surface) -> None:
        fonts = self.ctx.fonts
        result = self.session.result
        if result is not None and self._results_bg is not None:
            surface.blit(self._results_bg, (0, 0))
        else:
            self._draw_world(surface)
            if result is not None:
                self._results_bg = frozen_backdrop(surface)
                surface.blit(self._results_bg, (0, 0))
        draw_hud(surface, fonts, self.session, self.best_m, self.zone)
        if result is None:
            draw_zone_banner(surface, fonts, self.zone, self.zone_age)
        if result is not None:
            draw_results(
                surface,
                fonts,
                result,
                new_best=self.new_best,
                best_m=self.best_m,
                buttons=self.result_buttons,
            )

    def _draw_world(self, surface: pygame.Surface) -> None:
        terrain = self.session.terrain
        self.backdrop.draw(surface, self.camera)
        draw_terrain(surface, self.camera, terrain)
        draw_zone_signs(surface, self.camera, terrain, self.ctx.fonts)
        draw_distance_markers(
            surface, self.camera, terrain, self.ctx.fonts, self.start_x, best_m=self.best_m
        )
        draw_vehicle(surface, self.camera, self.session.vehicle, terrain.generator.height)
        surface.blit(prims.vignette(surface.get_size()), (0, 0))
