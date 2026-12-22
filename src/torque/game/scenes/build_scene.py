"""Build mode: edit the vehicle design, check budget and issues, save/load, start a run."""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from pathlib import Path

import pygame

from torque.config import GameRules
from torque.domain.daily import daily_seed, today
from torque.domain.design import LinkKind, VehicleDesign, WheelKind
from torque.domain.parts import Catalog
from torque.domain.persistence import PersistenceError
from torque.domain.sharing import Challenge, SharingError, decode_any, encode_design
from torque.domain.validation import Severity, has_errors
from torque.game.editor import LEFT, BuildEditor, Tool
from torque.game.keymap import Action, Group
from torque.game.render import workshop
from torque.game.render.backdrop import Backdrop
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.vehicle import draw_design
from torque.game.scenes.base import GameContext, Navigator, Scene
from torque.game.tutorial import CORE_AT, STEPS, Tutorial
from torque.game.ui import theme
from torque.game.ui.clipboard import copy_text, paste_text
from torque.game.ui.icons import draw_tool_icon
from torque.game.ui.settings_panel import SettingsPanel, draw_sliders_icon, key_name
from torque.game.ui.widgets import (
    Button,
    ConfirmPrompt,
    IconPainter,
    ListPicker,
    TextPrompt,
    draw_key_hints,
    draw_keycap,
    draw_label,
    draw_meter,
    draw_panel,
    draw_pill,
    draw_raised,
    draw_side_panel,
    draw_text,
    key_hints_width,
    keycap_width,
    wrap_text,
)
from torque.physics.replay import verify
from torque.physics.session import InvalidDesignError

TOOLBAR_W = 210
PANEL_W = 300
_TILE_COLUMNS = 3
_TILE_H = 50
_TILE_MIN_H = 38
_TILE_GAP = 5
_ROW_H = 34
_PICK_PX = 14
_TOOLS_Y = 82
_BUILTIN_PREFIX = "[starter] "
_SEED_ACTIONS = (Action.PREV_SEED, Action.NEXT_SEED, Action.RANDOM_SEED, Action.DAILY)

Modal = TextPrompt | ListPicker | ConfirmPrompt | SettingsPanel


def _ctrl(event: pygame.event.Event) -> bool:
    return bool(event.mod & (pygame.KMOD_CTRL | pygame.KMOD_META))


def weight_row(design: VehicleDesign, catalog: Catalog, gravity: float) -> list[tuple[str, str]]:
    """What the vehicle presses down with once its balloons pull up: shown only with
    balloons, since otherwise it equals the mass."""
    if not design.balloons:
        return []
    lifted = design.lift(catalog) / abs(gravity)
    weight = design.mass(catalog) - lifted
    if weight <= 0.0:
        return [("Weight", f"floats (balloons lift {lifted:.0f})")]
    return [("Weight", f"{weight:.0f} kg (balloons lift {lifted:.0f})")]


def battery_row(design: VehicleDesign, catalog: Catalog, rules: GameRules) -> list[tuple[str, str]]:
    """Total charge and the most it can last: the distance drain plus each motor's draw at
    full throttle (rolling, no slip); the work the motors do shortens it further."""
    capacity = design.battery_capacity(rules.battery_capacity_j, catalog)
    per_m = rules.battery_capacity_j / rules.battery_range_m
    spec = catalog.motor_wheel
    for w in design.wheels:
        if w.kind is WheelKind.MOTOR:
            size = catalog.wheel_sizes[w.size]
            per_m += spec.spin_draw * size.mass_scale * spec.max_torque / size.radius
    return [("Battery", f"{capacity / 1000:.0f} kJ, under {capacity / per_m:.0f} m")]


def beam_row(design: VehicleDesign, catalog: Catalog) -> list[tuple[str, str]]:
    """How much push the longest beam takes before it folds: shown only with beams long
    enough to buckle."""
    longest = max(
        (design.link_length(lk) for lk in design.links if lk.kind is LinkKind.BEAM), default=0.0
    )
    if longest <= catalog.joints.buckle_from_m:
        return []
    limit = catalog.joints.buckling(longest)
    return [("Longest beam", f"{longest:.1f} m, folds at {limit / 1000:.1f} kN")]


def wing_row(design: VehicleDesign, catalog: Catalog) -> list[tuple[str, str]]:
    """How fast the vehicle can fly before its weakest (longest) wing flutters: shown only
    with wings."""
    spans = [design.link_length(lk) for lk in design.links if lk.kind is LinkKind.WING]
    if not spans:
        return []
    top = catalog.wing.top_speed_for(max(spans))
    return [("Wing top speed", f"{top * 3.6:.0f} km/h")]


class BuildScene(Scene):
    def __init__(self, ctx: GameContext, nav: Navigator, design: VehicleDesign) -> None:
        super().__init__(ctx, nav)
        display = ctx.config.display
        area = ctx.config.rules.build_area
        self.camera = Camera(
            (0, 0, 1, 1),
            pixels_per_metre=1.0,
            center=((area.min_x + area.max_x) / 2, (area.min_y + area.max_y) / 2 - 0.3),
        )
        self.width, self.height = 0, 0
        self.backdrop = Backdrop((display.width, display.height), workshop.SEED)
        self.viewport = pygame.Rect(0, 0, 0, 0)
        self._fit_ppm = 1.0
        self.editor = BuildEditor(design, ctx.config.rules, ctx.catalog)
        self._saved_state = design.model_dump_json()
        """The design as last saved or loaded: anything else is unsaved work."""
        self._file: Path | None = None
        """The file this design was last saved to or loaded from: saving there needs no asking."""
        self.seed = random.randrange(1, 100_000)
        self.challenge: Challenge | None = None
        """A friend's run to beat; it is raced as a ghost on its own track."""
        self.challenge_verified = False
        self.modal: Modal | None = None
        self.status: tuple[str, theme.Color] | None = None
        if ctx.scores.notice is not None:
            self._say(ctx.scores.notice, theme.WARN)
        self.tutorial: Tutorial | None = None
        if self.status is None and not ctx.designs.list_names():
            self._say("New here? Press F1 for a one-minute tutorial.")
        self.tool_buttons: dict[Tool, Button] = {}
        self.buttons: list[Button] = []
        self.resize((display.width, display.height))

    def on_enter(self) -> None:
        self.ctx.audio.stop_loops()

    # ---- layout --------------------------------------------------------------------------

    def resize(self, size: tuple[int, int]) -> None:
        if size == (self.width, self.height):
            return
        self.width, self.height = size
        time = self.backdrop.time
        self.backdrop = Backdrop(size, workshop.SEED)
        self.backdrop.time = time
        self.viewport = pygame.Rect(
            TOOLBAR_W, 0, max(1, self.width - TOOLBAR_W - PANEL_W), max(1, self.height)
        )
        area = self.ctx.config.rules.build_area
        fit = max(
            5.0,
            min(
                (self.viewport.width - 60) / (area.max_x - area.min_x),
                (self.viewport.height - 200) / (area.max_y - area.min_y),
            ),
        )
        zoom = self.camera.ppm / self._fit_ppm  # keep the player's zoom relative to the fit
        self._fit_ppm = fit
        self.camera.viewport = (
            self.viewport.x,
            self.viewport.y,
            self.viewport.width,
            self.viewport.height,
        )
        self.camera.ppm = fit * zoom
        self._layout_buttons()

    def _layout_buttons(self) -> None:
        self.tool_buttons.clear()
        self.buttons.clear()
        x, w = 12, TOOLBAR_W - 24
        tile_w = (w - (_TILE_COLUMNS - 1) * _TILE_GAP) // _TILE_COLUMNS
        rows = -(-len(Tool) // _TILE_COLUMNS)
        # below the tiles: the design label, three rows of actions, grid snap, then Run
        below = 28 + 4 * _ROW_H + 64 + 6
        room = (self.height - _TOOLS_Y - below + _TILE_GAP) // rows - _TILE_GAP
        tile_h = max(_TILE_MIN_H, min(_TILE_H, room))
        for i, tool in enumerate(Tool):
            row, col = divmod(i, _TILE_COLUMNS)
            button = Button(
                pygame.Rect(
                    x + col * (tile_w + _TILE_GAP),
                    _TOOLS_Y + row * (tile_h + _TILE_GAP),
                    tile_w,
                    tile_h,
                ),
                tool.short_label,
                self._tool_setter(tool),
                hotkey_hint=self.ctx.keymap.tool_key(tool),
                icon=self._icon_painter(tool),
                tile=True,
            )
            self.tool_buttons[tool] = button
            self.buttons.append(button)
        y = _TOOLS_Y + rows * (tile_h + _TILE_GAP) - _TILE_GAP
        self._file_label_y = y + 12
        y += 28
        actions: list[tuple[str, str, Callable[[], None]]] = [
            ("New", "^N", self._new),
            ("Load", "^O", self._open_load),
            ("Save", "^S", self._open_save),
            ("Undo", "^Z", self.editor.undo),
            ("Share", "^C", self._copy_vehicle),
            ("Paste", "^V", self._paste),
        ]
        half = (w - 6) // 2
        for i, (label, hint, action) in enumerate(actions):
            rect = pygame.Rect(x + (i % 2) * (half + 6), y + (i // 2) * _ROW_H, half, _ROW_H - 4)
            self.buttons.append(Button(rect, label, action, hotkey_hint=hint))
        y += -(-len(actions) // 2) * _ROW_H
        self.snap_button = Button(
            pygame.Rect(x, y, w, _ROW_H - 4),
            "Grid snap",
            self._toggle_snap,
            hotkey_hint=self.ctx.keymap.label(Action.SNAP),
        )
        self.buttons.append(self.snap_button)
        self.run_button = Button(
            pygame.Rect(x, self.height - 64, w, 48),
            "Run  \u25b6",
            self._run,
            hotkey_hint="Enter",
            primary=True,
        )
        self.buttons.append(self.run_button)
        self.buttons.append(
            Button(pygame.Rect(158, 18, 40, 28), "", self._open_settings, icon=draw_sliders_icon)
        )

    @staticmethod
    def _icon_painter(tool: Tool) -> IconPainter:
        def paint(canvas: Canvas, rect: pygame.Rect, active: bool) -> None:
            draw_tool_icon(canvas, tool, rect, active)

        return paint

    def _tool_setter(self, tool: Tool) -> Callable[[], None]:
        def set_tool() -> None:
            self.editor.tool = tool

        return set_tool

    # ---- actions -------------------------------------------------------------------------

    def _toggle_tutorial(self) -> None:
        """F1: start the tutorial on an empty design (after asking, if work would go), or end it."""
        if self.tutorial is not None:
            self.tutorial = None
            self._say("Tutorial closed. F1 starts it again.")
        elif self.has_unsaved_changes:
            self.modal = ConfirmPrompt(
                "Start the tutorial?",
                "It starts a new design. Undo brings this one back.",
                "start",
                self._start_tutorial,
            )
        else:
            self._start_tutorial(True)

    def _start_tutorial(self, yes: bool) -> None:
        self.modal = None
        if yes:
            self._new()
            self.status = None
            self.editor.tool = Tool.BEAM
            self.tutorial = Tutorial()

    def _new(self) -> None:
        design = VehicleDesign(name="untitled")
        design.add_node(*CORE_AT, is_core=True)
        self.editor.replace_design(design)
        self._mark_saved()  # a bare core has nothing to lose
        self._say("New design. Start by connecting beams to the core.")

    def _toggle_snap(self) -> None:
        self.editor.snap = not self.editor.snap
        self._say(f"Grid snap {'on' if self.editor.snap else 'off'}.")

    @property
    def has_unsaved_changes(self) -> bool:
        return self.editor.design.model_dump_json() != self._saved_state

    def _mark_saved(self, file: Path | None = None) -> None:
        self._file = file
        self._saved_state = self.editor.design.model_dump_json()

    def confirm_quit(self) -> None:
        message = (
            "Unsaved changes to this design will be lost."
            if self.has_unsaved_changes
            else "Your design is saved."
        )
        self.modal = ConfirmPrompt("Quit Torque?", message, "quit", self._quit)

    def _quit(self, yes: bool) -> None:
        self.modal = None
        if yes:
            self.nav.quit()

    def _open_settings(self) -> None:
        self.modal = self.settings_panel(
            (self.width, self.height), self._layout_buttons, self._close_modal
        )

    def _close_modal(self) -> None:
        self.modal = None

    def _open_save(self) -> None:
        self._ask_name(self.editor.design.name)

    def _ask_name(self, name: str) -> None:
        self.modal = TextPrompt("Save design as:", name, self._save_as)

    def _save_as(self, name: str | None) -> None:
        self.modal = None
        if name is None:
            return
        designs = self.ctx.designs
        path = designs.path_for(name)
        # an undone load brings back another design: its name no longer matches the file
        is_own_file = path == self._file == designs.path_for(self.editor.design.name)
        if designs.exists(name) and not is_own_file:

            def answered(yes: bool) -> None:
                if yes:
                    self._write_as(name)
                else:
                    self._ask_name(name)  # back to choosing a name

            self.modal = ConfirmPrompt(
                "Replace saved design?", f"{path.stem} is already saved.", "replace", answered
            )
            return
        self._write_as(name)

    def _write_as(self, name: str) -> None:
        self.modal = None
        if name != self.editor.design.name:
            self.editor.rename(name)
        try:
            path = self.ctx.designs.save(self.editor.design)
        except OSError as exc:
            self._say(f"Save failed: {exc}", theme.ERROR)
            return
        self._mark_saved(path)
        self._say(f"Saved to {path}", theme.OK)
        self.ctx.audio.play("confirm")

    def _open_load(self) -> None:
        names = [_BUILTIN_PREFIX + d.name for d in self.ctx.builtin_designs]
        names += self.ctx.designs.list_names()
        self.modal = ListPicker("Load design:", names, self._load)

    def _load(self, name: str | None) -> None:
        self.modal = None
        if name is None:
            return
        file: Path | None = None
        try:
            if name.startswith(_BUILTIN_PREFIX):
                base = name.removeprefix(_BUILTIN_PREFIX)
                design = next(d for d in self.ctx.builtin_designs if d.name == base)
                design = design.model_copy(deep=True)
            else:
                design = self.ctx.designs.load(name)
                file = self.ctx.designs.path_for(name)
        except (PersistenceError, StopIteration) as exc:
            self._say(f"Load failed: {exc}", theme.ERROR)
            return
        self.editor.replace_design(design)
        self._mark_saved(file)
        self._say(f"Loaded {design.name}.", theme.OK)
        self.ctx.audio.play("confirm")

    def _copy_vehicle(self) -> None:
        if copy_text(encode_design(self.editor.design)):
            self._say("Vehicle code copied: paste it to a friend.", theme.OK)
            self.ctx.audio.play("confirm")
        else:
            self._say("Could not use the clipboard.", theme.ERROR)
            self.ctx.audio.play("error")

    def _paste(self) -> None:
        text = paste_text()
        if not text:
            self._say("The clipboard is empty: copy a vehicle or challenge code first.", theme.WARN)
            self.ctx.audio.play("error")
            return
        try:
            item = decode_any(text)
        except SharingError as exc:
            message = str(exc)
            self._say(message[:1].upper() + message[1:], theme.ERROR)
            self.ctx.audio.play("error")
            return
        if isinstance(item, Challenge):
            self.accept_challenge(item)
        else:
            self.import_design(item)

    def import_design(self, design: VehicleDesign) -> None:
        """Load a shared vehicle and save it, under a fresh name if the name is taken."""
        base, n = design.name, 2
        while self.ctx.designs.exists(design.name):
            design = design.model_copy(update={"name": f"{base} ({n})"})
            n += 1
        self.editor.replace_design(design)
        try:
            path = self.ctx.designs.save(design)
        except OSError as exc:
            self._say(f"Imported {design.name}, but saving failed: {exc}", theme.WARN)
        else:
            self._mark_saved(path)
            self._say(f"Imported {design.name}.", theme.OK)
        self.ctx.audio.play("confirm")

    def accept_challenge(self, challenge: Challenge) -> None:
        """Race a friend's run: switch to its track and check its distance by replaying it."""
        try:
            self.challenge_verified = verify(challenge, self.ctx.config, self.ctx.catalog)
        except InvalidDesignError:
            self._say("Their vehicle breaks the rules of this version of the game.", theme.ERROR)
            self.ctx.audio.play("error")
            return
        self.seed = challenge.seed
        self.challenge = challenge
        who = challenge.nickname or "A friend"
        if self.challenge_verified:
            note = ""
        elif challenge.same_physics:
            note = " (could not verify it)"
        else:
            note = " on another version of the game, so it can't be verified"
        self._say(
            f"{who} reached {challenge.distance_m:.1f} m on track {challenge.seed}{note}. Beat it!",
            theme.OK if self.challenge_verified else theme.WARN,
        )
        self.ctx.audio.play("confirm")

    def _take_their_vehicle(self) -> None:
        if self.challenge is not None:
            self.import_design(self.challenge.design.model_copy(deep=True))

    def _drop_challenge(self) -> None:
        if self.challenge is not None:
            self.challenge = None
            self._say("Challenge dropped.")
            self.ctx.audio.play("remove")

    def _set_seed(self, seed: int) -> None:
        self.seed = seed
        if self.challenge is not None and self.challenge.seed != seed:
            self.challenge = None
            self._say("Challenge dropped: it is raced on its own track.")

    def _run(self) -> None:
        if has_errors(self.editor.issues):
            self._say("Fix the errors listed on the right first.", theme.ERROR)
            self.ctx.audio.play("error")
            return
        challenge = self.challenge if self.challenge and self.challenge.seed == self.seed else None
        if self.tutorial is not None:
            self.tutorial.started_run(self.editor.design)
        self.nav.open_run(self.editor.design, self.seed, challenge)

    def _say(self, text: str, color: theme.Color = theme.TEXT) -> None:
        self.status = (text, color)

    # ---- events --------------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        if self.modal is not None:
            self.modal.handle_event(event)
            return
        if event.type == pygame.KEYDOWN:
            self._handle_key(event)
            return
        if event.type == pygame.MOUSEBUTTONDOWN and any(
            b.handle_event(event) for b in self.buttons
        ):
            self.ctx.audio.play("click", 0.8)
            return
        pos = getattr(event, "pos", None)
        if event.type == pygame.MOUSEWHEEL:
            self.camera.zoom(1.1**event.y, pygame.mouse.get_pos())
            return
        if pos is None:
            return
        wx, wy = self.camera.screen_to_world(*pos)
        pick = _PICK_PX / self.camera.ppm
        if event.type == pygame.MOUSEMOTION:
            self.editor.pointer_move(wx, wy)
            return
        before = self._edit_state()
        if event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
            if self.viewport.collidepoint(pos):
                self.editor.pointer_down(wx, wy, event.button, pick)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == LEFT:
            self.editor.pointer_up(wx, wy, event.button, pick)
        self._edit_sound(before)
        if self.editor.message:
            self._say(self.editor.message, theme.WARN)

    def _edit_state(self) -> tuple[int, str]:
        d = self.editor.design
        parts = len(d.nodes) + len(d.links) + len(d.wheels) + len(d.thrusters) + len(d.hinges)
        parts += len(d.balloons) + len(d.gyros)
        return parts, d.model_dump_json()

    def _edit_sound(self, before: tuple[int, str]) -> None:
        """Place / remove / tweak / refuse, judged from how the design changed."""
        parts, state = self._edit_state()
        audio = self.ctx.audio
        if parts > before[0]:
            audio.play("place")
        elif parts < before[0]:
            audio.play("remove")
        elif state != before[1]:
            audio.play("select", 0.6)
        elif self.editor.message:
            audio.play("error", 0.7)

    def _handle_key(self, event: pygame.event.Event) -> None:
        key = event.key
        if _ctrl(event):
            ctrl_actions: dict[int, Callable[[], None]] = {
                pygame.K_z: self.editor.redo if event.mod & pygame.KMOD_SHIFT else self.editor.undo,
                pygame.K_y: self.editor.redo,
                pygame.K_s: self._open_save,
                pygame.K_o: self._open_load,
                pygame.K_n: self._new,
                pygame.K_c: self._copy_vehicle,
                pygame.K_v: self._paste,
            }
            if key in ctrl_actions:
                ctrl_actions[key]()
            return
        if key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self._run()
            return
        if key == pygame.K_ESCAPE:
            self.confirm_quit()
            return
        if key == pygame.K_F1:
            self._toggle_tutorial()
            return
        if key == pygame.K_F2:
            self._open_settings()
            return
        name = key_name(key)
        tool = self.ctx.keymap.tool_for(name)
        if tool is not None:
            if tool is not self.editor.tool:
                self.ctx.audio.play("select", 0.7)
            self.editor.tool = tool
            return
        self._act(self.ctx.keymap.action_for(name, Group.BUILD))

    def _act(self, action: Action | None) -> None:
        match action:
            case Action.SOUND:
                on = self.toggle_sound()
                self._say(f"Sound {'on' if on else 'off'}.")
                self.ctx.audio.play("select", 0.7)
            case Action.SNAP:
                self._toggle_snap()
            case Action.PREV_SEED:
                self._set_seed(max(1, self.seed - 1))
            case Action.NEXT_SEED:
                self._set_seed(self.seed + 1)
            case Action.RANDOM_SEED:
                self._set_seed(random.randrange(1, 100_000))
            case Action.DAILY:
                self._set_seed(daily_seed(today()))
                self._say(f"Daily challenge track for {today().isoformat()}.", theme.OK)
            case Action.TAKE_VEHICLE:
                self._take_their_vehicle()
            case Action.DROP_CHALLENGE:
                self._drop_challenge()

    def update(self, dt: float) -> None:
        self.backdrop.update(dt)
        for tool, button in self.tool_buttons.items():
            button.active = tool is self.editor.tool
        self.snap_button.active = self.editor.snap
        self.run_button.disabled = has_errors(self.editor.issues)

    # ---- drawing -------------------------------------------------------------------------

    def draw(self, canvas: Canvas) -> None:
        self._draw_workspace(canvas)
        self._draw_toolbar(canvas)
        self._draw_panel(canvas)
        if self.status is not None:
            text, color = self.status
            font = self.ctx.fonts.normal
            pill = pygame.Rect(0, 0, font.size(text)[0] + 40, 34)
            pill.midbottom = (self.viewport.centerx, self.height - 16)
            draw_panel(canvas, pill, 225, radius=17)
            canvas.circle((pill.x + 18, pill.centery), 4, color)
            draw_text(canvas, font, text, (pill.x + 30, pill.centery), theme.TEXT, anchor="midleft")
        if self.tutorial is not None:
            self._draw_tutorial(canvas, self.tutorial)
        if self.modal is not None:
            self.modal.draw(canvas, self.ctx.fonts)

    def _draw_tutorial(self, canvas: Canvas, tutorial: Tutorial) -> None:
        """The step's card above the build area, circles where to work, and a frame on its tool."""
        fonts = self.ctx.fonts
        step = tutorial.step(self.editor.design)
        for target in step.targets:
            center = self.camera.world_to_screen(*target)
            ring = pygame.Rect(0, 0, 32, 32)
            ring.center = round(center[0]), round(center[1])
            canvas.rect_outline(ring, theme.OK, 3, 16)
        if step.tool is not None and step.tool is not self.editor.tool:
            canvas.rect_outline(self.tool_buttons[step.tool].rect.inflate(4, 4), theme.OK, 2, 9)
        width = min(500, self.viewport.width - 24)
        lines = wrap_text(fonts.normal, step.text, width - 32)
        card = pygame.Rect(0, 10, width, 40 + 20 * len(lines))
        card.centerx = self.viewport.centerx
        draw_panel(canvas, card, 245)
        title = f"{STEPS.index(step) + 1}/{len(STEPS)}  {step.title}"
        draw_text(canvas, fonts.bold, title, (card.x + 16, card.y + 9), theme.OK)
        close = [("F1", "close")]
        x = card.right - key_hints_width(fonts, close)
        draw_key_hints(canvas, fonts, close, (x, card.y + 8), theme.TEXT_DIM)
        for i, line in enumerate(lines):
            draw_text(canvas, fonts.normal, line, (card.x + 16, card.y + 32 + 20 * i))

    def _draw_workspace(self, canvas: Canvas) -> None:
        cam = self.camera
        area = self.ctx.config.rules.build_area
        workshop.draw_backdrop(canvas, self.backdrop)
        canvas.set_clip(self.viewport)
        workshop.draw_floor(canvas, cam)

        x0, y0 = cam.world_to_screen(area.min_x, area.max_y)
        x1, y1 = cam.world_to_screen(area.max_x, area.min_y)
        area_rect = pygame.Rect(round(x0), round(y0), round(x1 - x0), round(y1 - y0))
        workshop.draw_hologram(canvas, area_rect)
        self._draw_grid(canvas, area_rect)
        self._draw_area_frame(canvas, area_rect)
        workshop.draw_shadows(canvas, cam, self.editor.design, self.ctx.catalog)

        issues = self.editor.issues
        bad_nodes = {n for i in issues if i.severity is Severity.ERROR for n in i.node_ids}
        bad_links = {lk for i in issues if i.severity is Severity.ERROR for lk in i.link_ids}
        hover = self.editor.design.node_at(*self.editor.cursor, _PICK_PX / cam.ppm)
        draw_design(
            canvas,
            cam,
            self.editor.design,
            catalog=self.ctx.catalog,
            bad_nodes=bad_nodes,
            bad_links=bad_links,
            hover_node=hover.id if hover else None,
            font=self.ctx.fonts.label,
        )
        workshop.draw_reflection(canvas, cam)
        canvas.set_clip(None)
        workshop.finish(canvas)
        canvas.set_clip(self.viewport)

        preview = self.editor.link_preview()
        if preview is not None:
            color = theme.OK if preview.valid else theme.ERROR
            a = cam.world_to_screen(*preview.start)
            b = cam.world_to_screen(*preview.end)
            canvas.dashed_line(a, b, 3, color)
            canvas.circle(b, 5, color)
            draw_pill(
                canvas,
                self.ctx.fonts.label,
                f"{preview.length:.2f} m",
                (b[0] + 36, b[1] - 18),
                color,
                text_color=theme.PANEL,
            )
        canvas.set_clip(None)

    def _draw_grid(self, canvas: Canvas, area_rect: pygame.Rect) -> None:
        cam = self.camera
        area = self.ctx.config.rules.build_area
        g = self.editor.grid_m if self.editor.snap else 1.0
        steps_x = round((area.max_x - area.min_x) / g)
        steps_y = round((area.max_y - area.min_y) / g)
        for i in range(1, steps_x):
            wx = area.min_x + i * g
            sx, _ = cam.world_to_screen(wx, 0)
            major = abs(wx - round(wx)) < 1e-6
            color = workshop.grid_color(canvas, major=major)
            canvas.hairline((sx, area_rect.top), (sx, area_rect.bottom - 1), color)
        for j in range(1, steps_y):
            wy = area.min_y + j * g
            _, sy = cam.world_to_screen(0, wy)
            major = abs(wy - round(wy)) < 1e-6
            color = workshop.grid_color(canvas, major=major)
            canvas.hairline((area_rect.left, sy), (area_rect.right - 1, sy), color)
        # metre labels along the left edge
        for m in range(int(area.min_y) + 1, int(area.max_y) + 1):
            _, sy = cam.world_to_screen(0, m)
            draw_text(
                canvas,
                self.ctx.fonts.label,
                f"{m} m",
                (area_rect.left - 8, sy),
                theme.TEXT_DIM,
                anchor="midright",
            )

    def _draw_area_frame(self, canvas: Canvas, area_rect: pygame.Rect) -> None:
        edge = theme.BUILD_AREA_EDGE
        canvas.rect_outline(area_rect, theme.shade(edge, 0.6), 1, 4)
        arm = 22
        for cx, cy, dx, dy in (
            (area_rect.left, area_rect.top, 1, 1),
            (area_rect.right - 1, area_rect.top, -1, 1),
            (area_rect.left, area_rect.bottom - 1, 1, -1),
            (area_rect.right - 1, area_rect.bottom - 1, -1, -1),
        ):
            canvas.glow((cx, cy), 34, edge, 110)
            canvas.line((cx, cy), (cx + dx * arm, cy), 3, edge)
            canvas.line((cx, cy), (cx, cy + dy * arm), 3, edge)
        area = self.ctx.config.rules.build_area
        size = f"BUILD AREA  {area.max_x - area.min_x:g} x {area.max_y - area.min_y:g} m"
        draw_label(
            canvas, self.ctx.fonts.label, size, (area_rect.left + 2, area_rect.top - 20), edge
        )

    def _draw_toolbar(self, canvas: Canvas) -> None:
        fonts = self.ctx.fonts
        rect = pygame.Rect(0, 0, TOOLBAR_W, self.height)
        draw_side_panel(canvas, rect, lit_edge="right")
        draw_logo(canvas, (28, 32))
        draw_text(canvas, fonts.title, "TORQUE", (48, 32), theme.TEXT, anchor="midleft")
        draw_label(canvas, fonts.label, "Parts & tools", (16, _TOOLS_Y - 20))
        draw_label(canvas, fonts.label, "Design", (16, self._file_label_y))
        for button in self.buttons:
            button.draw(canvas, fonts)

    def _draw_panel(self, canvas: Canvas) -> None:
        fonts = self.ctx.fonts
        rect = pygame.Rect(self.width - PANEL_W, 0, PANEL_W, self.height)
        draw_side_panel(canvas, rect, lit_edge="left")
        x, y = rect.x + 18, 18
        inner = PANEL_W - 36
        right = x + inner
        design = self.editor.design
        catalog = self.ctx.catalog

        draw_label(canvas, fonts.label, "Vehicle", (x, y))
        draw_text(canvas, fonts.title, design.name, (x, y + 14))
        y += 58

        budget = self.ctx.config.rules.budget
        cost = design.cost(catalog)
        draw_label(canvas, fonts.label, "Budget", (x, y))
        over = cost > budget
        draw_text(
            canvas,
            fonts.bold,
            f"{cost} / {budget}",
            (right, y - 3),
            theme.ERROR if over else theme.TEXT,
            anchor="topright",
        )
        draw_meter(
            canvas,
            pygame.Rect(x, y + 20, inner, 8),
            cost / budget,
            theme.ERROR if over else theme.ACCENT,
        )
        y += 42
        stats = [
            ("Mass", f"{design.mass(catalog):.0f} kg"),
            *weight_row(design, catalog, self.ctx.config.physics.gravity),
            *battery_row(design, catalog, self.ctx.config.rules),
            *wing_row(design, catalog),
            *beam_row(design, catalog),
            (
                "Parts",
                f"{len(design.nodes)} nodes  {len(design.links)} links  "
                f"{len(design.wheels)} wheels",
            ),
        ]
        for label, value in stats:
            draw_text(canvas, fonts.normal, label, (x, y), theme.TEXT_DIM)
            draw_text(canvas, fonts.normal, value, (right, y), anchor="topright")
            y += 22
        y = self._divider(canvas, x, y + 6, inner)

        daily = self.seed == daily_seed(today())
        draw_label(canvas, fonts.label, "Track seed", (x, y))
        seed_text = draw_text(canvas, fonts.large, str(self.seed), (x, y + 14), theme.ACCENT)
        if daily:
            draw_pill(
                canvas,
                fonts.label,
                "DAILY",
                (seed_text.right + 30, seed_text.centery),
                theme.OK,
                text_color=theme.PANEL,
            )
        y = self._draw_keycaps(canvas, self._keys(*_SEED_ACTIONS), right, y + 17) + 29
        if self.challenge is not None:
            y = self._draw_challenge(canvas, self.challenge, x, y, right)
        best = self.ctx.scores.best(design.name, self.seed)
        best_text = f"{best.distance_m:.1f} m" if best else "no runs yet"
        draw_text(canvas, fonts.normal, "Best on this track", (x, y), theme.TEXT_DIM)
        draw_text(canvas, fonts.bold, best_text, (right, y), anchor="topright")
        y = self._divider(canvas, x, y + 28, inner)

        draw_label(canvas, fonts.label, "Checks", (x, y))
        y += 20
        issues = self.editor.issues
        if not issues:
            canvas.circle((x + 5, y + 9), 4, theme.OK)
            draw_text(canvas, fonts.bold, "Ready to run", (x + 16, y), theme.OK)
            y += 24
        for issue in issues:
            color = theme.ERROR if issue.severity is Severity.ERROR else theme.WARN
            canvas.circle((x + 5, y + 9), 4, color)
            for line in wrap_text(fonts.small, issue.message, inner - 16):
                draw_text(canvas, fonts.small, line, (x + 16, y + 1), theme.TEXT)
                y += 18
            y += 6

        self._draw_tool_card(canvas, pygame.Rect(x - 6, self.height - 206, inner + 12, 190))

    def _keys(self, *actions: Action) -> tuple[str, ...]:
        return tuple(self.ctx.keymap.label(a) for a in actions)

    def _draw_keycaps(self, canvas: Canvas, keys: tuple[str, ...], right: int, y: int) -> int:
        """Right-aligned row of key caps; returns ``y``."""
        font = self.ctx.fonts.label
        x = right - sum(keycap_width(font, k) + 4 for k in keys) + 4
        for key in keys:
            x = draw_keycap(canvas, font, key, (x, y)).right + 4
        return y

    def _draw_challenge(
        self, canvas: Canvas, challenge: Challenge, x: int, y: int, right: int
    ) -> int:
        fonts = self.ctx.fonts
        draw_label(canvas, fonts.label, "Challenge", (x, y), theme.OK)
        self._draw_keycaps(
            canvas, self._keys(Action.TAKE_VEHICLE, Action.DROP_CHALLENGE), right, y - 3
        )
        who = challenge.nickname or "a friend"
        draw_text(canvas, fonts.bold, f"{who}  {challenge.distance_m:.1f} m", (x, y + 16))
        verified = self.challenge_verified
        if verified:
            mark, color = "verified", theme.OK
        else:
            mark = "unverified" if challenge.same_physics else "other version"
            color = theme.WARN
        draw_text(canvas, fonts.small, mark, (right, y + 18), color, anchor="topright")
        return y + 44

    def _divider(self, canvas: Canvas, x: int, y: int, width: int) -> int:
        canvas.hairline((x, y), (x + width, y), theme.PANEL_EDGE)
        return y + 14

    def _draw_tool_card(self, canvas: Canvas, card: pygame.Rect) -> None:
        fonts = self.ctx.fonts
        draw_raised(canvas, card, theme.PANEL_RAISED, 10, border=(*theme.PANEL_EDGE, 255))
        tool = self.editor.tool
        icon = pygame.Rect(card.x + 14, card.y + 12, 24, 24)
        draw_tool_icon(canvas, tool, icon, True)
        draw_text(
            canvas,
            fonts.bold,
            tool.label,
            (icon.right + 10, icon.centery),
            theme.ACCENT,
            anchor="midleft",
        )
        y = icon.bottom + 8
        actuate, rocket = self._keys(Action.ACTUATE, Action.ROCKET)
        hint = tool.hint.format(actuate=actuate, rocket=rocket)
        for line in wrap_text(fonts.small, hint, card.width - 28):
            draw_text(canvas, fonts.small, line, (card.x + 14, y), theme.TEXT)
            y += 18
        y = card.bottom - 3 * 26 - 6
        for hints in (
            [("RMB", "delete"), ("Wheel", "zoom"), ("F1", "help")],
            [("Ctrl|Z", "undo"), ("Ctrl|Y", "redo")],
            [("Enter", "run"), ("F2", "settings"), ("Esc", "quit")],
        ):
            draw_key_hints(canvas, fonts, hints, (card.x + 14, y), theme.TEXT_DIM)
            y += 26


def draw_logo(canvas: Canvas, center: tuple[float, float]) -> None:
    """Small gear mark used next to the wordmark."""
    teeth = 8
    gear: list[tuple[float, float]] = []
    for k in range(teeth * 4):
        # four points a tooth: flat tips and roots
        a = (k - 0.5) * math.tau / (teeth * 4)
        r = 14.5 if k % 4 < 2 else 10.5
        gear.append((center[0] + math.cos(a) * r, center[1] + math.sin(a) * r))
    canvas.glow(center, 30, theme.ACCENT, 90)
    canvas.polygon(gear, theme.ACCENT)
    canvas.shade_sphere(center, 11.0, gloss=0.6, strength=0.5)
    canvas.circle(center, 5.5, theme.ACCENT_DARK)
    canvas.circle(center, 4.5, theme.PANEL)
