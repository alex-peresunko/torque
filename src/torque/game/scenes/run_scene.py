"""Run mode: simulate the vehicle over the terrain, follow it with the camera, show results."""

from __future__ import annotations

import pygame

from torque import __version__
from torque.domain.design import VehicleDesign
from torque.domain.sharing import Challenge, encode_challenge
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
    Rival,
    draw_hud,
    draw_results,
    draw_toast,
    draw_zone_banner,
    frozen_backdrop,
    results_buttons,
    results_card,
)
from torque.game.scenes.base import GameContext, Navigator, Scene
from torque.game.ui import theme
from torque.game.ui.clipboard import copy_text
from torque.game.ui.widgets import Button, TextPrompt, draw_pill
from torque.net.leaderboard import Submitted
from torque.physics.replay import ReplayDriver
from torque.physics.session import FixedStepper, InvalidDesignError, RunSession, ThrottleMode

_LOOK_AHEAD_M = 3.0
_VIEW_MARGIN = 0.3
"""The driver never gets closer to a screen edge than this fraction of the half-view."""
_GHOST_ALPHA = 105
_TOAST_S = 3.5


class RunScene(Scene):
    def __init__(
        self,
        ctx: GameContext,
        nav: Navigator,
        design: VehicleDesign,
        seed: int,
        challenge: Challenge | None = None,
    ) -> None:
        super().__init__(ctx, nav)
        self.design = design.model_copy(deep=True)
        self.seed = seed
        self.challenge = challenge if challenge is not None and challenge.seed == seed else None
        self.ghost: ReplayDriver | None = None
        self._ghost_layer: pygame.Surface | None = None
        self.modal: TextPrompt | None = None
        self.toast: tuple[str, theme.Color, float] | None = None
        self.online: tuple[str, theme.Color] | None = None
        """Where this run stands on the online leaderboard, once posted."""
        display = ctx.config.display
        size = (display.width, display.height)
        self.backdrop = Backdrop(size, seed)
        self.camera = Camera((0, 0, *size), display.pixels_per_metre)
        self._manual = False
        self._results_bg: pygame.Surface | None = None
        retry, share, build = results_buttons(results_card(size))
        self.result_buttons = [
            Button(retry, "Retry", self._start, hotkey_hint="R", primary=True),
            Button(share, "Share", self.share, centered=True),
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
        for button, rect in zip(
            self.result_buttons, results_buttons(results_card(size)), strict=True
        ):
            button.rect = rect
        self._results_bg = None  # re-captured at the new size

    def _start(self) -> None:
        cfg = self.ctx.config
        self.session = RunSession(self.design, self.seed, cfg, self.ctx.catalog)
        self.sounds = RunSounds(self.ctx.audio, self.session)
        if self._manual:
            self.session.toggle_throttle_mode()
        self.ghost = None
        if self.challenge is not None:
            c = self.challenge
            try:
                self.ghost = ReplayDriver(c.design, c.seed, c.inputs, cfg, self.ctx.catalog)
            except InvalidDesignError:
                self.ghost = None  # their vehicle is not valid in this version: race the number
        self.stepper = FixedStepper(cfg.physics.dt, cfg.physics.max_substeps)
        x, y = self.session.vehicle.position
        self.camera.cx, self.camera.cy = x + _LOOK_AHEAD_M, y
        self.start_x = x
        best = self.ctx.scores.best(self.design.name, self.seed)
        self.best_m = best.distance_m if best else None
        self.recorded = False
        self.new_best = False
        self.posted = False
        self.online = None
        self._results_bg = None
        self.zone = self.session.terrain.generator.zone_at(x)
        self.zone_age = 99.0

    # ---- events --------------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        if self.modal is not None:
            self.modal.handle_event(event)
            return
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
            elif event.key == pygame.K_c and self.session.is_over:
                self.share()
        elif event.type == pygame.MOUSEWHEEL:
            self.camera.zoom(1.1**event.y)

    def update(self, dt: float) -> None:
        keys = pygame.key.get_pressed()
        forward = keys[pygame.K_d] or keys[pygame.K_RIGHT]
        backward = keys[pygame.K_a] or keys[pygame.K_LEFT]
        self.session.set_manual_throttle(float(forward) - float(backward))
        self.session.set_thrust(bool(keys[pygame.K_SPACE]))

        self.backdrop.update(dt)
        for reply in self.ctx.leaderboard.replies():
            if isinstance(reply, Submitted) and reply.seed == self.seed:
                self._show_receipt(reply)
        if self.toast is not None:
            text, color, age = self.toast
            self.toast = (text, color, age + dt) if age + dt < _TOAST_S else None
        if self.modal is not None:
            return  # the run is over while the nickname prompt is open; nothing to simulate
        for _ in range(self.stepper.consume(dt)):
            self.session.step()
            if self.ghost is not None and not self.session.is_over:
                self.ghost.step()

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
                self._post_online()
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
        rival = self._rival()
        draw_hud(surface, fonts, self.session, self.best_m, self.zone, rival=rival)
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
                rival=rival,
            )
        if result is not None and self.online is not None:
            card = results_card(surface.get_size())
            text, color = self.online
            draw_pill(
                surface,
                fonts.bold,
                text,
                (card.centerx, card.bottom + 26),
                color,
                text_color=theme.PANEL,
                pad=(16, 6),
            )
        if self.toast is not None:
            draw_toast(surface, fonts, self.toast[0], self.toast[1])
        if self.modal is not None:
            self.modal.draw(surface, fonts)

    def _draw_world(self, surface: pygame.Surface) -> None:
        terrain = self.session.terrain
        self.backdrop.draw(surface, self.camera)
        draw_terrain(surface, self.camera, terrain)
        draw_zone_signs(surface, self.camera, terrain, self.ctx.fonts)
        draw_distance_markers(
            surface, self.camera, terrain, self.ctx.fonts, self.start_x, best_m=self.best_m
        )
        if self.ghost is not None:
            self._draw_ghost(surface)
        draw_vehicle(surface, self.camera, self.session.vehicle, terrain.generator.height)
        surface.blit(prims.vignette(surface.get_size()), (0, 0))

    def _draw_ghost(self, surface: pygame.Surface) -> None:
        assert self.ghost is not None and self.challenge is not None
        if self._ghost_layer is None or self._ghost_layer.get_size() != surface.get_size():
            self._ghost_layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
        layer = self._ghost_layer
        layer.fill((0, 0, 0, 0))
        vehicle = self.ghost.session.vehicle
        draw_vehicle(layer, self.camera, vehicle)
        layer.set_alpha(_GHOST_ALPHA)
        surface.blit(layer, (0, 0))
        x, y = vehicle.position
        sx, sy = self.camera.world_to_screen(x, y + 1.2)
        name = self.challenge.nickname or "ghost"
        draw_pill(surface, self.ctx.fonts.label, name, (sx, sy), theme.PANEL, alpha=150)

    def _rival(self) -> Rival | None:
        if self.challenge is None:
            return None
        ghost_m = self.ghost.session.distance if self.ghost is not None else None
        name = self.challenge.nickname or "rival"
        return Rival(name, self.challenge.distance_m, ghost_m)

    # ---- sharing -------------------------------------------------------------------------

    def share(self) -> None:
        """Copy this run as a challenge code; asks for a nickname the first time."""
        if self.session.result is None:
            return
        if not self.ctx.profile.profile.nickname:
            self.modal = TextPrompt("Your nickname, shown to friends:", "", self._nickname_done, 24)
            return
        copied = copy_text(encode_challenge(self.make_challenge()))
        if copied:
            self._toast("Challenge copied: paste it to a friend.", theme.OK)
            self.ctx.audio.play("confirm")
        else:
            self._toast("Could not use the clipboard.", theme.ERROR)
            self.ctx.audio.play("error")

    def make_challenge(self) -> Challenge:
        result = self.session.result
        assert result is not None, "only finished runs are shared"
        return Challenge(
            design=self.design,
            seed=self.seed,
            nickname=self.ctx.profile.profile.nickname,
            distance_m=result.distance_m,
            time_s=result.time_s,
            inputs=list(self.session.inputs),
            game_version=__version__,
        )

    def _nickname_done(self, name: str | None) -> None:
        self.modal = None
        if name is None:
            return
        if not self.ctx.profile.set_nickname(name):
            self._toast("A nickname needs at least one letter or digit.", theme.WARN)
            return
        self.share()
        if self.new_best:
            self._post_online()

    def _post_online(self) -> None:
        """Send a new personal best to the online leaderboard (if on, and we have a name)."""
        profile = self.ctx.profile.profile
        board = self.ctx.leaderboard
        if self.posted or not board.enabled or not profile.auto_submit:
            return
        if not profile.nickname:
            self.online = ("Share to pick a nickname and post online", theme.TEXT_DIM)
            return
        self.posted = True
        board.submit(profile.token, self.make_challenge())
        self.online = ("Posting to the online leaderboard...", theme.TEXT_DIM)

    def _show_receipt(self, reply: Submitted) -> None:
        receipt = reply.receipt
        if receipt is None:
            self.online = (f"Not posted: {reply.error}", theme.WARN)
            self.ctx.audio.play("error", 0.6)
        elif receipt.stored:
            self.online = (f"Online: #{receipt.rank} on track {self.seed}", theme.OK)
            self.ctx.audio.play("chime", 0.7)
        else:
            self.online = (
                f"Online: your best here is {receipt.best_m:.1f} m (#{receipt.rank})",
                theme.ACCENT,
            )

    def _toast(self, text: str, color: theme.Color) -> None:
        self.toast = (text, color, 0.0)
