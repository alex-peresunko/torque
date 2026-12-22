"""Run mode: simulate the vehicle over the terrain, follow it with the camera, show results."""

from __future__ import annotations

import math

import pygame

from torque import __version__
from torque.domain.design import VehicleDesign
from torque.domain.sharing import Challenge, encode_challenge, version_tag
from torque.game.audio.run_sounds import RunSounds
from torque.game.keymap import Action, Group
from torque.game.render.ambience import draw_drift
from torque.game.render.backdrop import Backdrop, scenery_at, sun_position
from torque.game.render.birds_fx import draw_birds
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas, Frozen
from torque.game.render.cave_fx import draw_crystals
from torque.game.render.dust import Dust
from torque.game.render.grass import draw_grass
from torque.game.render.ground import (
    draw_cave_backs,
    draw_cave_roofs,
    draw_terrain,
    dust_color,
    inside_cave,
)
from torque.game.render.gusts import Gusts
from torque.game.render.hud import (
    Rival,
    TrickPopup,
    draw_hud,
    draw_results,
    draw_toast,
    draw_trick_popup,
    draw_zone_banner,
    frozen_backdrop,
    results_buttons,
    results_card,
    trick_popup,
)
from torque.game.render.ice_fx import draw_ice
from torque.game.render.lamps import draw_headlight, world_lamps
from torque.game.render.moods import mood_at
from torque.game.render.obstacles_fx import draw_obstacles
from torque.game.render.scarf import Scarf
from torque.game.render.signs import draw_distance_markers, draw_fuel_boxes, draw_zone_signs
from torque.game.render.sparks import Sparks
from torque.game.render.storm_fx import StormFx
from torque.game.render.vehicle import draw_vehicle
from torque.game.render.water_fx import Splashes, draw_water
from torque.game.scenes.base import GameContext, Navigator, Scene
from torque.game.ui import theme
from torque.game.ui.clipboard import copy_text
from torque.game.ui.settings_panel import SettingsPanel, key_code, key_name
from torque.game.ui.widgets import Button, ConfirmPrompt, TextPrompt, draw_pill
from torque.physics.interpolation import PoseHistory
from torque.physics.replay import ReplayDriver
from torque.physics.session import (
    FixedStepper,
    InvalidDesignError,
    RunSession,
    ThrottleMode,
)
from torque.physics.tricks import TrickTracker
from torque.physics.wind import zone_wind

_LOOK_AHEAD_M = 3.0
_VIEW_MARGIN = 0.3
_SKY_LOOK_M = 10.0
"""The view rises to show a storm cloud or a flock this close to the driver."""
_HIGH_FLOCK_M = 4.5
"""Flocks flying higher than this over the hills are worth raising the view for."""
_SKY_RAISE_M = 2.8
"""The driver never gets closer to a screen edge than this fraction of the half-view."""
_GHOST_ALPHA = 105
_CRASH_S = 3.0
"""Real seconds of slow motion after the driver hits the ground, before the results."""
_CRASH_SCALE = 0.25
_CRASH_ZOOM = 1.5
_SNAP_S = 0.5
"""Real seconds of the brief slow-down when a part snaps mid-run."""
_SNAP_SCALE = 0.35
_TOAST_S = 3.5
_SHAKE_FROM_NS = 30.0
"""Landings harder than this (N·s) shake the camera..."""
_SHAKE_FULL_NS = 95.0
"""...up to full strength here."""
_SHAKE_MAX_M = 0.22
_SHAKE_DECAY = 7.0
SPEEDS = (1, 2, 4, 8)
"""Fast-forward levels cycled with F."""


def _skips_slow_motion(event: pygame.event.Event) -> bool:
    if event.type == pygame.MOUSEBUTTONDOWN:
        return True
    return event.type == pygame.KEYDOWN and event.key in (pygame.K_SPACE, pygame.K_RETURN)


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
        self.modal: TextPrompt | ConfirmPrompt | SettingsPanel | None = None
        self.toast: tuple[str, theme.Color, float] | None = None
        display = ctx.config.display
        size = (display.width, display.height)
        self.backdrop = Backdrop(size, seed)
        self.camera = Camera((0, 0, *size), display.pixels_per_metre)
        self._crash_ppm: float | None = None
        """The zoom before the crash camera moved in; restored on the next start."""
        self._manual = False
        self._results_bg: Frozen | None = None
        retry, share, build = results_buttons(results_card(size))
        self.result_buttons = [
            Button(retry, "Retry", self._start, primary=True),
            Button(share, "Share", self.share, centered=True),
            Button(build, "Build", self.nav.open_build, centered=True),
        ]
        self._show_keys()
        self._start()

    def _show_keys(self) -> None:
        self.result_buttons[0].hotkey_hint = self.ctx.keymap.label(Action.RESTART)

    def _close_modal(self) -> None:
        self.modal = None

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
        if self._crash_ppm is not None:
            self.camera.ppm = self._crash_ppm
            self._crash_ppm = None
        self.crash_age: float | None = None
        """Real seconds since the crash slow motion began; None outside it."""
        self.snap_age: float | None = None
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
        self.tricks = TrickTracker(self.session.vehicle)
        self.popup: tuple[TrickPopup, float] | None = None
        self.stepper = FixedStepper(cfg.physics.dt, cfg.physics.max_substeps)
        self.dust = Dust(self.seed)
        self.sparks = Sparks(self.seed)
        self.gusts = Gusts(self.seed)
        self.storm_fx = StormFx(self.seed)
        self.splashes = Splashes(self.seed)
        self.scarf = Scarf(self.session.vehicle)
        self.shake = 0.0
        """Camera shake amplitude, metres; decays each frame."""
        self._sky_look = 0.0
        """0..1: how far the view has risen to show a storm cloud or a flock."""
        self._shake_t = 0.0
        self.poses = PoseHistory(self.session.world.space)
        self.ghost_poses = (
            PoseHistory(self.ghost.session.world.space) if self.ghost is not None else None
        )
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
        self._breaks = 0

    @property
    def showing_results(self) -> bool:
        """The run is over and any crash slow motion has played out."""
        return self.session.is_over and self.crash_age is None

    def _time_scale(self, dt: float) -> float:
        """Slow motion: deep after a crash, a short dip when a part snaps."""
        if self.crash_age is not None:
            self.crash_age += dt
            if self.crash_age >= _CRASH_S:
                self.crash_age = None
                return 1.0
            return _CRASH_SCALE
        if self.snap_age is not None:
            self.snap_age += dt
            if self.snap_age >= _SNAP_S:
                self.snap_age = None
                return 1.0
            # ease back to full speed over the second half
            back = max(0.0, (self.snap_age - _SNAP_S * 0.5) / (_SNAP_S * 0.5))
            return _SNAP_SCALE + (1.0 - _SNAP_SCALE) * back
        return 1.0

    def _simulate(self, steps: int) -> None:
        """Take ``steps`` physics steps: the run, its ghost, tricks, and after a crash the
        aftermath for the slow motion."""
        for i in range(steps):
            if i == steps - 1:  # frames are drawn between the last two steps
                self.poses.snapshot()
                if self.ghost_poses is not None:
                    self.ghost_poses.snapshot()
            if self.session.is_over:
                if self.crash_age is not None:
                    self.session.aftermath_step()
                continue
            self.session.step()
            if self.ghost is not None and not self.session.is_over:
                self.ghost.step()
            if not self.session.is_over:
                landed = self.tricks.step(self.session.world.dt)
                if landed:
                    self.popup = (trick_popup(landed), 0.0)
                    self.sounds.trick(len(landed))

    def _watch_for_drama(self) -> None:
        """Start slow motion on a crash, or a dip when the vehicle breaks."""
        session = self.session
        breaks = session.vehicle.broken_count
        if breaks > self._breaks and not session.is_over:
            self.snap_age = 0.0
        self._breaks = breaks
        result = session.result
        crashed = result is not None and result.reason.is_crash
        if crashed and not self.recorded:
            self.crash_age = 0.0
            self.snap_age = None
            self._crash_ppm = self.camera.ppm

    # ---- events --------------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        if self.modal is not None:
            self.modal.handle_event(event)
            return
        if self.crash_age is not None and _skips_slow_motion(event):
            self.crash_age = None  # skip to the results
            return
        if self.showing_results and event.type == pygame.MOUSEBUTTONDOWN:
            for button in self.result_buttons:
                if button.handle_event(event):
                    return
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_b):
                self._leave()
            elif event.key == pygame.K_F2:
                self.modal = self.settings_panel(
                    self.backdrop.size, self._show_keys, self._close_modal
                )
            elif event.key == pygame.K_SPACE and self.showing_results:
                self._start()
            else:
                self._act(self.ctx.keymap.action_for(key_name(event.key), Group.RUN))
        elif event.type == pygame.MOUSEWHEEL:
            self.camera.zoom(1.1**event.y)

    def _act(self, action: Action | None) -> None:
        match action:
            case Action.RESTART:
                self._start()
            case Action.THROTTLE_MODE if not self.session.is_over:
                mode = self.session.toggle_throttle_mode()
                self._manual = mode is ThrottleMode.MANUAL
            case Action.ACTUATE:
                self.session.toggle_actuators()
            case Action.ROCKET:
                self.session.ignite()
            case Action.SOUND:
                self.toggle_sound()
            case Action.SPEED:
                self.cycle_speed()
            case Action.SHARE if self.showing_results:
                self.share()

    def _held(self, action: Action, arrow: int) -> bool:
        """Whether the action's key, or its arrow key, is down."""
        keys = pygame.key.get_pressed()
        code = key_code(self.ctx.keymap.key(action))
        return bool(keys[arrow] or (code is not None and keys[code]))

    def _leave(self) -> None:
        """Back to the build screen; a run still going asks first (the modal pauses it)."""
        if self.showing_results:
            self.nav.open_build()
        else:
            self.modal = ConfirmPrompt(
                "Leave this run?", "The run so far will be lost.", "leave", self._left
            )

    def confirm_quit(self) -> None:
        message = "Your vehicle has unsaved changes."
        self.modal = ConfirmPrompt("Quit Torque?", message, "quit", self._quit)

    def _quit(self, yes: bool) -> None:
        self.modal = None
        if yes:
            self.nav.quit()

    def _left(self, yes: bool) -> None:
        self.modal = None
        if yes:
            self.nav.open_build()

    def update(self, dt: float) -> None:
        forward = self._held(Action.FORWARD, pygame.K_RIGHT)
        backward = self._held(Action.BACKWARD, pygame.K_LEFT)
        self.session.set_manual_throttle(float(forward) - float(backward))

        self.backdrop.update(dt)
        if self.toast is not None:
            text, color, age = self.toast
            self.toast = (text, color, age + dt) if age + dt < _TOAST_S else None
        if self.modal is not None:
            return  # a question or the settings are open: the run waits
        speed = self.ctx.prefs.speed
        scale = self._time_scale(dt)
        steps = self.stepper.consume(dt * scale, speed)
        self._simulate(steps)
        if self.popup is not None:
            self.popup = (self.popup[0], self.popup[1] + dt)

        terrain = self.session.terrain
        self._watch_for_drama()
        if self.crash_age is not None and self._crash_ppm is not None:
            target = min(self.camera.zoom_limits[1], self._crash_ppm * _CRASH_ZOOM)
            self.camera.ppm += (target - self.camera.ppm) * (1.0 - math.exp(-3.0 * dt))
        self.dust.update(
            dt * speed * scale,
            self.session.vehicle,
            terrain.generator.height,
            lambda x: dust_color(terrain, x),
        )
        self.sparks.update(
            dt * speed * scale if steps else 0.0, self.session.vehicle, self.sounds.last_impact
        )
        self.scarf.update(dt * speed * scale, self.session.vehicle)
        self.gusts.update(dt * speed * scale, self.session.vehicle.air, self.camera)
        strikes = self.session.take_strikes()
        for strike in strikes:
            self.sounds.strike(strike)
        self.storm_fx.update(dt * speed * scale, strikes, self.session.vehicle)
        self._update_water(dt * speed * scale)
        for clatter in self.session.take_clatters():
            self.sounds.clatter(clatter)
        x, y = self.poses.position(self.session.vehicle.core.body, self.stepper.alpha)
        # the camera eases over simulated time, so it keeps up when fast-forwarding
        if self.crash_age is not None:
            # close in on the driver instead of looking ahead
            self.camera.follow((x, y), dt * 2.0)
        else:
            self.camera.follow(
                (x + _LOOK_AHEAD_M, y + 0.5 + self._sky_raise(x, dt)),
                dt * speed,
                velocity=self.session.vehicle.velocity,
            )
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
        self._update_shake(dt)

    def draw(self, canvas: Canvas) -> None:
        fonts = self.ctx.fonts
        result = self.session.result if self.showing_results else None
        if result is not None and self._results_bg is not None and self._results_bg.owner is canvas:
            canvas.draw_frozen(self._results_bg)
        else:
            self._draw_world(canvas)
            if result is not None:
                self._results_bg = frozen_backdrop(canvas)
                canvas.draw_frozen(self._results_bg)
        rival = self._rival()
        draw_hud(
            canvas,
            fonts,
            self.session,
            self.best_m,
            self.zone,
            keymap=self.ctx.keymap,
            rival=rival,
            speed=self.ctx.prefs.speed,
        )
        if result is None:
            wind = zone_wind(self.seed, self.zone)
            draw_zone_banner(canvas, fonts, self.zone, self.zone_age, wind)
            if self.popup is not None:
                draw_trick_popup(canvas, fonts, *self.popup)
        if result is not None:
            draw_results(
                canvas,
                fonts,
                result,
                new_best=self.new_best,
                best_m=self.best_m,
                buttons=self.result_buttons,
                rival=rival,
                tricks=self.tricks.stats,
            )
        if self.toast is not None:
            draw_toast(canvas, fonts, self.toast[0], self.toast[1])
        if self.modal is not None:
            self.modal.draw(canvas, fonts)

    def _update_water(self, dt: float) -> None:
        session = self.session
        splashes = session.take_splashes()
        if splashes:
            hardest = max(splashes, key=lambda splash: splash[2])
            self.sounds.splash(hardest[2], mud=hardest[3])
        core = session.vehicle.core.body.position
        diver = (core.x, core.y) if session.under_s > 0.0 else None
        surface = session.terrain.generator.water_level(core.x)
        self.splashes.update(dt, splashes, diver, surface)

    def _sky_raise(self, x: float, dt: float) -> float:
        """How far to raise the view so a storm cloud or high flock near the driver is in
        sight (m)."""
        lo, hi = x - _SKY_LOOK_M, x + _SKY_LOOK_M + 6.0
        session = self.session
        near = bool(session.storms.clouds_between(lo, hi)) or any(
            f.height > _HIGH_FLOCK_M and lo <= f.center_x(session.time) <= hi
            for f in session.birds.flocks_between(lo, hi)
        )
        target = 1.0 if near else 0.0
        self._sky_look += (target - self._sky_look) * (1.0 - math.exp(-1.5 * dt))
        return self._sky_look * _SKY_RAISE_M

    def _update_shake(self, dt: float) -> None:
        hit = self.sounds.last_impact
        if hit > _SHAKE_FROM_NS:
            level = min(1.0, (hit - _SHAKE_FROM_NS) / (_SHAKE_FULL_NS - _SHAKE_FROM_NS))
            self.shake = max(self.shake, _SHAKE_MAX_M * level)
        self.shake *= math.exp(-_SHAKE_DECAY * dt)
        if self.shake < 0.002:
            self.shake = 0.0
        self._shake_t += dt

    def _shake_offset(self) -> tuple[float, float]:
        """A jolt mostly up and down, from incommensurate sines so it never looks looped."""
        if not self.shake:
            return 0.0, 0.0
        t = self._shake_t
        dx = math.sin(t * 47.0) * 0.6 + math.sin(t * 83.0) * 0.4
        dy = math.sin(t * 59.0 + 1.3) * 0.7 + math.sin(t * 97.0) * 0.3
        return self.shake * 0.5 * dx, self.shake * dy

    def _draw_world(self, canvas: Canvas) -> None:
        dx, dy = self._shake_offset()
        self.camera.cx += dx
        self.camera.cy += dy
        try:
            self._draw_scene(canvas)
        finally:
            self.camera.cx -= dx
            self.camera.cy -= dy

    def _draw_scene(self, canvas: Canvas) -> None:
        terrain = self.session.terrain
        gen = terrain.generator
        mood = mood_at(gen, self.camera.cx)
        if not inside_cave(self.camera, terrain):
            self.backdrop.draw(canvas, self.camera, *scenery_at(gen, self.camera.cx), mood)
        lamps = world_lamps(self.session, self.camera, mood, self.storm_fx)
        canvas.set_light(mood.light, lamps)
        draw_cave_backs(canvas, self.camera, terrain)
        draw_crystals(canvas, self.camera, terrain)
        draw_grass(canvas, self.camera, terrain, mood, front=False)
        draw_terrain(canvas, self.camera, terrain)
        draw_ice(canvas, self.camera, terrain)
        draw_cave_roofs(canvas, self.camera, terrain)
        draw_zone_signs(canvas, self.camera, terrain, self.ctx.fonts)
        draw_distance_markers(
            canvas, self.camera, terrain, self.ctx.fonts, self.start_x, best_m=self.best_m
        )
        draw_fuel_boxes(canvas, self.camera, self.session.fuel)
        draw_water(canvas, self.camera, terrain, self.session.time, front=False)
        self.storm_fx.draw_clouds(canvas, self.camera, self.session.storms, self.session.time)
        if self.ghost is not None and self.ghost_poses is not None:
            with self.ghost_poses.blended(self.stepper.alpha):
                self._draw_ghost(canvas)
        self.dust.draw(canvas, self.camera)
        with self.poses.blended(self.stepper.alpha):
            draw_obstacles(canvas, self.camera, self.session.obstacles, self.session.time)
            self.scarf.draw(canvas, self.camera, self.scarf.knot_at(self.session.vehicle))
            draw_vehicle(
                canvas,
                self.camera,
                self.session.vehicle,
                terrain.generator.height,
                font=self.ctx.fonts.label,
            )
            draw_headlight(canvas, self.camera, self.session.vehicle, mood)
        wheels = [
            (w.body.position.x, w.body.position.y - w.shape.radius, w.shape.radius)
            for w in self.session.vehicle.wheels.values()
        ]
        draw_grass(canvas, self.camera, terrain, mood, wheels, front=True)
        draw_ice(canvas, self.camera, terrain, shine=True)
        draw_water(canvas, self.camera, terrain, self.session.time, front=True)
        self.splashes.draw(canvas, self.camera)
        self.sparks.draw(canvas, self.camera)
        draw_birds(canvas, self.camera, self.session.birds, self.session.time)
        self.storm_fx.draw_pops(canvas, self.camera)
        self.gusts.draw(canvas, self.camera)
        canvas.set_light()
        self.storm_fx.draw_bolts(canvas, self.camera)
        draw_drift(canvas, self.camera, mood, self.backdrop.time, gen.height)
        canvas.post_process(sun_position(canvas.get_size(), mood), mood)
        canvas.vignette()
        self.storm_fx.draw_flash(canvas)

    def _draw_ghost(self, canvas: Canvas) -> None:
        assert self.ghost is not None and self.challenge is not None
        vehicle = self.ghost.session.vehicle
        with canvas.group(_GHOST_ALPHA) as layer:
            draw_vehicle(layer, self.camera, vehicle)
        x, y = vehicle.position
        sx, sy = self.camera.world_to_screen(x, y + 1.2)
        name = self.challenge.nickname or "ghost"
        draw_pill(canvas, self.ctx.fonts.label, name, (sx, sy), theme.PANEL, alpha=150)

    def _rival(self) -> Rival | None:
        if self.challenge is None:
            return None
        ghost_m = self.ghost.session.distance if self.ghost is not None else None
        name = self.challenge.nickname or "rival"
        return Rival(name, self.challenge.distance_m, ghost_m)

    # ---- sharing -------------------------------------------------------------------------

    def cycle_speed(self) -> int:
        """Next fast-forward level (1x after the fastest). Physics is unchanged, only quicker."""
        prefs = self.ctx.prefs
        prefs.speed = (
            SPEEDS[(SPEEDS.index(prefs.speed) + 1) % len(SPEEDS)] if prefs.speed in SPEEDS else 1
        )
        self.ctx.audio.play("click")
        return prefs.speed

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
            game_version=version_tag(__version__),
        )

    def _nickname_done(self, name: str | None) -> None:
        self.modal = None
        if name is None:
            return
        if not self.ctx.profile.set_nickname(name):
            self._toast("A nickname needs at least one letter or digit.", theme.WARN)
            return
        self.share()

    def _toast(self, text: str, color: theme.Color) -> None:
        self.toast = (text, color, 0.0)
