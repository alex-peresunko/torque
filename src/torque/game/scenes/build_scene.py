"""Build mode: edit the vehicle design, check budget and issues, save/load, start a run."""

from __future__ import annotations

import math
import random
from collections.abc import Callable

import pygame

from torque.domain.daily import daily_seed, today
from torque.domain.design import VehicleDesign
from torque.domain.persistence import PersistenceError
from torque.domain.sharing import Challenge, SharingError, decode_any, encode_design
from torque.domain.validation import Severity, has_errors
from torque.game.editor import LEFT, BuildEditor, Tool
from torque.game.render import prims
from torque.game.render.camera import Camera
from torque.game.render.draw import draw_design, draw_ground
from torque.game.scenes.base import GameContext, Navigator, Scene
from torque.game.ui import theme
from torque.game.ui.clipboard import copy_text, paste_text
from torque.game.ui.icons import draw_tool_icon
from torque.game.ui.leaderboard_view import LeaderboardView
from torque.game.ui.widgets import (
    Button,
    IconPainter,
    ListPicker,
    TextPrompt,
    draw_key_hints,
    draw_keycap,
    draw_label,
    draw_meter,
    draw_panel,
    draw_pill,
    draw_text,
    keycap_width,
    wrap_text,
)
from torque.net.leaderboard import BoardEntry, BoardLoaded, ChallengeLoaded
from torque.physics.replay import verify
from torque.physics.session import InvalidDesignError

TOOLBAR_W = 210
PANEL_W = 300
_TILE_COLUMNS = 3
_TILE_H = 50
_TILE_GAP = 6
_PICK_PX = 14
_TOOLS_Y = 82
_BUILTIN_PREFIX = "[starter] "

Modal = TextPrompt | ListPicker | LeaderboardView


def _ctrl(event: pygame.event.Event) -> bool:
    return bool(event.mod & (pygame.KMOD_CTRL | pygame.KMOD_META))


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
        self.viewport = pygame.Rect(0, 0, 0, 0)
        self._fit_ppm = 1.0
        self.editor = BuildEditor(design, ctx.config.rules, ctx.catalog)
        self.seed = random.randrange(1, 100_000)
        self.challenge: Challenge | None = None
        """A friend's run to beat; it is raced as a ghost on its own track."""
        self.challenge_verified = False
        self.modal: Modal | None = None
        self.status: tuple[str, theme.Color] | None = None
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
        for i, tool in enumerate(Tool):
            row, col = divmod(i, _TILE_COLUMNS)
            button = Button(
                pygame.Rect(
                    x + col * (tile_w + _TILE_GAP),
                    _TOOLS_Y + row * (_TILE_H + _TILE_GAP),
                    tile_w,
                    _TILE_H,
                ),
                tool.short_label,
                self._tool_setter(tool),
                hotkey_hint=tool.key,
                icon=self._icon_painter(tool),
                tile=True,
            )
            self.tool_buttons[tool] = button
            self.buttons.append(button)
        rows = -(-len(Tool) // _TILE_COLUMNS)
        y = _TOOLS_Y + rows * (_TILE_H + _TILE_GAP) - _TILE_GAP
        self._file_label_y = y + 14
        y += 32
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
            rect = pygame.Rect(x + (i % 2) * (half + 6), y + (i // 2) * 36, half, 32)
            self.buttons.append(Button(rect, label, action, hotkey_hint=hint))
        y += -(-len(actions) // 2) * 36
        self.snap_button = Button(
            pygame.Rect(x, y, w, 32), "Grid snap", self._toggle_snap, hotkey_hint="G"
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

    @staticmethod
    def _icon_painter(tool: Tool) -> IconPainter:
        def paint(surface: pygame.Surface, rect: pygame.Rect, active: bool) -> None:
            draw_tool_icon(surface, tool, rect, active)

        return paint

    def _tool_setter(self, tool: Tool) -> Callable[[], None]:
        def set_tool() -> None:
            self.editor.tool = tool

        return set_tool

    # ---- actions -------------------------------------------------------------------------

    def _new(self) -> None:
        design = VehicleDesign(name="untitled")
        area = self.ctx.config.rules.build_area
        design.add_node(0.0, min(area.max_y, 1.5), is_core=True)
        self.editor.replace_design(design)
        self._say("New design. Start by connecting beams to the core.")

    def _toggle_snap(self) -> None:
        self.editor.snap = not self.editor.snap
        self._say(f"Grid snap {'on' if self.editor.snap else 'off'}.")

    def _open_save(self) -> None:
        self.modal = TextPrompt("Save design as:", self.editor.design.name, self._save_as)

    def _save_as(self, name: str | None) -> None:
        self.modal = None
        if name is None:
            return
        if name != self.editor.design.name:
            self.editor.rename(name)
        try:
            path = self.ctx.designs.save(self.editor.design)
        except OSError as exc:
            self._say(f"Save failed: {exc}", theme.ERROR)
            return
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
        try:
            if name.startswith(_BUILTIN_PREFIX):
                base = name.removeprefix(_BUILTIN_PREFIX)
                design = next(d for d in self.ctx.builtin_designs if d.name == base)
                design = design.model_copy(deep=True)
            else:
                design = self.ctx.designs.load(name)
        except (PersistenceError, StopIteration) as exc:
            self._say(f"Load failed: {exc}", theme.ERROR)
            return
        self.editor.replace_design(design)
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
        taken = set(self.ctx.designs.list_names())
        base, n = design.name, 2
        while self.ctx.designs.path_for(design.name).stem in taken:
            design = design.model_copy(update={"name": f"{base} ({n})"})
            n += 1
        self.editor.replace_design(design)
        try:
            self.ctx.designs.save(design)
        except OSError as exc:
            self._say(f"Imported {design.name}, but saving failed: {exc}", theme.WARN)
        else:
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
        note = "" if self.challenge_verified else " (could not verify it)"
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

    # ---- online leaderboard ----------------------------------------------------------------

    def open_board(self) -> None:
        board = self.ctx.leaderboard
        if not board.enabled:
            self._say("The online leaderboard is off (set TORQUE_LEADERBOARD_URL).", theme.WARN)
            self.ctx.audio.play("error")
            return
        self.modal = LeaderboardView(
            self.seed,
            self.ctx.profile.profile.nickname,
            on_pick=self._race_entry,
            on_close=self._close_modal,
            on_refresh=lambda: board.fetch_board(self.seed),
            on_rename=self._ask_nickname,
        )
        board.fetch_board(self.seed)
        self.ctx.audio.play("select", 0.7)

    def _race_entry(self, entry: BoardEntry) -> None:
        if isinstance(self.modal, LeaderboardView):
            self.modal.busy(f"Loading {entry.nickname}'s run...")
        self.ctx.leaderboard.fetch_challenge(self.seed, entry.nickname)

    def _close_modal(self) -> None:
        self.modal = None

    def _ask_nickname(self) -> None:
        def done(name: str | None) -> None:
            if name is not None and not self.ctx.profile.set_nickname(name):
                self._say("A nickname needs at least one letter or digit.", theme.WARN)
            self.open_board()

        self.modal = TextPrompt(
            "Your nickname, shown to friends:", self.ctx.profile.profile.nickname, done, 24
        )

    def _poll_leaderboard(self) -> None:
        view = self.modal if isinstance(self.modal, LeaderboardView) else None
        for reply in self.ctx.leaderboard.replies():
            if isinstance(reply, BoardLoaded) and view is not None and reply.seed == view.seed:
                if reply.entries is not None:
                    view.show(reply.entries)
                else:
                    view.fail(reply.error or "could not load the board")
            elif isinstance(reply, ChallengeLoaded) and view is not None:
                if reply.challenge is None:
                    view.fail(reply.error or "could not load that run")
                    self.ctx.audio.play("error")
                else:
                    self.modal = None
                    self.accept_challenge(reply.challenge)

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
        tool = Tool.for_key(pygame.key.name(key))
        if tool is not None:
            if tool is not self.editor.tool:
                self.ctx.audio.play("select", 0.7)
            self.editor.tool = tool
        elif key == pygame.K_v:
            on = self.ctx.audio.toggle_mute()
            self._say(f"Sound {'on' if on else 'off'}.")
            self.ctx.audio.play("select", 0.7)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self._run()
        elif key == pygame.K_g:
            self._toggle_snap()
        elif key == pygame.K_LEFTBRACKET:
            self._set_seed(max(1, self.seed - 1))
        elif key == pygame.K_RIGHTBRACKET:
            self._set_seed(self.seed + 1)
        elif key == pygame.K_r:
            self._set_seed(random.randrange(1, 100_000))
        elif key == pygame.K_d:
            self._set_seed(daily_seed(today()))
            self._say(f"Daily challenge track for {today().isoformat()}.", theme.OK)
        elif key == pygame.K_i:
            self._take_their_vehicle()
        elif key == pygame.K_b:
            self.open_board()
        elif key == pygame.K_x:
            self._drop_challenge()
        elif key == pygame.K_ESCAPE:
            self.nav.quit()

    def update(self, dt: float) -> None:
        self._poll_leaderboard()
        for tool, button in self.tool_buttons.items():
            button.active = tool is self.editor.tool
        self.snap_button.active = self.editor.snap
        self.run_button.disabled = has_errors(self.editor.issues)

    # ---- drawing -------------------------------------------------------------------------

    def draw(self, surface: pygame.Surface) -> None:
        self._draw_workspace(surface)
        self._draw_toolbar(surface)
        self._draw_panel(surface)
        if self.status is not None:
            text, color = self.status
            font = self.ctx.fonts.normal
            pill = pygame.Rect(0, 0, font.size(text)[0] + 40, 34)
            pill.midbottom = (self.viewport.centerx, self.height - 16)
            draw_panel(surface, pill, 225, radius=17)
            prims.circle(surface, (pill.x + 18, pill.centery), 4, color)
            draw_text(
                surface, font, text, (pill.x + 30, pill.centery), theme.TEXT, anchor="midleft"
            )
        if self.modal is not None:
            self.modal.draw(surface, self.ctx.fonts)

    def _draw_workspace(self, surface: pygame.Surface) -> None:
        cam = self.camera
        area = self.ctx.config.rules.build_area
        surface.set_clip(self.viewport)
        surface.blit(
            prims.vertical_gradient(
                self.viewport.size, ((0.0, theme.BUILD_BG_TOP), (1.0, theme.BUILD_BG))
            ),
            self.viewport.topleft,
        )
        x_lo, x_hi = cam.visible_x_range(margin_m=1.0)
        draw_ground(surface, cam, [(x_lo, 0.0), (x_hi, 0.0)], lambda _x: 0.0)

        x0, y0 = cam.world_to_screen(area.min_x, area.max_y)
        x1, y1 = cam.world_to_screen(area.max_x, area.min_y)
        area_rect = pygame.Rect(round(x0), round(y0), round(x1 - x0), round(y1 - y0))
        prims.rounded_rect(surface, area_rect, (*theme.BUILD_AREA, 150), 4)
        self._draw_grid(surface, area_rect)
        self._draw_area_frame(surface, area_rect)

        issues = self.editor.issues
        bad_nodes = {n for i in issues if i.severity is Severity.ERROR for n in i.node_ids}
        bad_links = {lk for i in issues if i.severity is Severity.ERROR for lk in i.link_ids}
        hover = self.editor.design.node_at(*self.editor.cursor, _PICK_PX / cam.ppm)
        draw_design(
            surface,
            cam,
            self.editor.design,
            catalog=self.ctx.catalog,
            bad_nodes=bad_nodes,
            bad_links=bad_links,
            hover_node=hover.id if hover else None,
        )

        preview = self.editor.link_preview()
        if preview is not None:
            color = theme.OK if preview.valid else theme.ERROR
            a = cam.world_to_screen(*preview.start)
            b = cam.world_to_screen(*preview.end)
            prims.dashed_line(surface, a, b, 3, color)
            prims.circle(surface, b, 5, color)
            draw_pill(
                surface,
                self.ctx.fonts.label,
                f"{preview.length:.2f} m",
                (b[0] + 36, b[1] - 18),
                color,
                text_color=theme.PANEL,
            )
        surface.set_clip(None)

    def _draw_grid(self, surface: pygame.Surface, area_rect: pygame.Rect) -> None:
        cam = self.camera
        area = self.ctx.config.rules.build_area
        g = self.editor.grid_m if self.editor.snap else 1.0
        steps_x = round((area.max_x - area.min_x) / g)
        steps_y = round((area.max_y - area.min_y) / g)
        for i in range(1, steps_x):
            wx = area.min_x + i * g
            sx, _ = cam.world_to_screen(wx, 0)
            major = abs(wx - round(wx)) < 1e-6
            color = theme.BUILD_GRID_MAJOR if major else theme.BUILD_GRID
            pygame.draw.line(surface, color, (sx, area_rect.top), (sx, area_rect.bottom - 1))
        for j in range(1, steps_y):
            wy = area.min_y + j * g
            _, sy = cam.world_to_screen(0, wy)
            major = abs(wy - round(wy)) < 1e-6
            color = theme.BUILD_GRID_MAJOR if major else theme.BUILD_GRID
            pygame.draw.line(surface, color, (area_rect.left, sy), (area_rect.right - 1, sy))
        # metre labels along the left edge
        for m in range(int(area.min_y) + 1, int(area.max_y) + 1):
            _, sy = cam.world_to_screen(0, m)
            draw_text(
                surface,
                self.ctx.fonts.label,
                f"{m} m",
                (area_rect.left - 8, sy),
                theme.TEXT_FAINT,
                anchor="midright",
            )

    def _draw_area_frame(self, surface: pygame.Surface, area_rect: pygame.Rect) -> None:
        edge = theme.BUILD_AREA_EDGE
        pygame.draw.rect(surface, theme.shade(edge, 0.55), area_rect, 1, border_radius=4)
        arm = 18
        for cx, cy, dx, dy in (
            (area_rect.left, area_rect.top, 1, 1),
            (area_rect.right - 1, area_rect.top, -1, 1),
            (area_rect.left, area_rect.bottom - 1, 1, -1),
            (area_rect.right - 1, area_rect.bottom - 1, -1, -1),
        ):
            prims.line(surface, (cx, cy), (cx + dx * arm, cy), 3, edge)
            prims.line(surface, (cx, cy), (cx, cy + dy * arm), 3, edge)
        area = self.ctx.config.rules.build_area
        size = f"BUILD AREA  {area.max_x - area.min_x:g} x {area.max_y - area.min_y:g} m"
        draw_label(
            surface, self.ctx.fonts.label, size, (area_rect.left + 2, area_rect.top - 20), edge
        )

    def _draw_toolbar(self, surface: pygame.Surface) -> None:
        fonts = self.ctx.fonts
        rect = pygame.Rect(0, 0, TOOLBAR_W, self.height)
        pygame.draw.rect(surface, theme.PANEL, rect)
        pygame.draw.line(surface, theme.PANEL_EDGE, rect.topright, rect.bottomright)
        draw_logo(surface, (28, 32))
        draw_text(surface, fonts.title, "TORQUE", (48, 32), theme.TEXT, anchor="midleft")
        draw_label(surface, fonts.label, "Parts & tools", (16, _TOOLS_Y - 20))
        draw_label(surface, fonts.label, "Design", (16, self._file_label_y))
        for button in self.buttons:
            button.draw(surface, fonts)

    def _draw_panel(self, surface: pygame.Surface) -> None:
        fonts = self.ctx.fonts
        rect = pygame.Rect(self.width - PANEL_W, 0, PANEL_W, self.height)
        pygame.draw.rect(surface, theme.PANEL, rect)
        pygame.draw.line(surface, theme.PANEL_EDGE, rect.topleft, rect.bottomleft)
        x, y = rect.x + 18, 18
        inner = PANEL_W - 36
        right = x + inner
        design = self.editor.design
        catalog = self.ctx.catalog

        draw_label(surface, fonts.label, "Vehicle", (x, y))
        draw_text(surface, fonts.title, design.name, (x, y + 14))
        y += 58

        budget = self.ctx.config.rules.budget
        cost = design.cost(catalog)
        draw_label(surface, fonts.label, "Budget", (x, y))
        over = cost > budget
        draw_text(
            surface,
            fonts.bold,
            f"{cost} / {budget}",
            (right, y - 3),
            theme.ERROR if over else theme.TEXT,
            anchor="topright",
        )
        draw_meter(
            surface,
            pygame.Rect(x, y + 20, inner, 8),
            cost / budget,
            theme.ERROR if over else theme.ACCENT,
        )
        y += 42
        stats = [
            ("Mass", f"{design.mass(catalog):.0f} kg"),
            (
                "Parts",
                f"{len(design.nodes)} nodes  {len(design.links)} links  "
                f"{len(design.wheels)} wheels",
            ),
        ]
        for label, value in stats:
            draw_text(surface, fonts.normal, label, (x, y), theme.TEXT_DIM)
            draw_text(surface, fonts.normal, value, (right, y), anchor="topright")
            y += 22
        y = self._divider(surface, x, y + 6, inner)

        y = self._draw_track(surface, x, y, right)
        best = self.ctx.scores.best(design.name, self.seed)
        best_text = f"{best.distance_m:.1f} m" if best else "no runs yet"
        draw_text(surface, fonts.normal, "Best on this track", (x, y), theme.TEXT_DIM)
        draw_text(surface, fonts.bold, best_text, (right, y), anchor="topright")
        y = self._divider(surface, x, y + 28, inner)

        draw_label(surface, fonts.label, "Checks", (x, y))
        y += 20
        issues = self.editor.issues
        if not issues:
            prims.circle(surface, (x + 5, y + 9), 4, theme.OK)
            draw_text(surface, fonts.bold, "Ready to run", (x + 16, y), theme.OK)
            y += 24
        for issue in issues:
            color = theme.ERROR if issue.severity is Severity.ERROR else theme.WARN
            prims.circle(surface, (x + 5, y + 9), 4, color)
            for line in wrap_text(fonts.small, issue.message, inner - 16):
                draw_text(surface, fonts.small, line, (x + 16, y + 1), theme.TEXT)
                y += 18
            y += 6

        self._draw_tool_card(surface, pygame.Rect(x - 6, self.height - 206, inner + 12, 190))

    def _draw_track(self, surface: pygame.Surface, x: int, y: int, right: int) -> int:
        """Seed (with the daily tag), the online board key and the active challenge."""
        fonts = self.ctx.fonts
        daily = self.seed == daily_seed(today())
        draw_label(surface, fonts.label, "Track seed", (x, y))
        seed_text = draw_text(surface, fonts.large, str(self.seed), (x, y + 14), theme.ACCENT)
        if daily:
            draw_pill(
                surface,
                fonts.label,
                "DAILY",
                (seed_text.right + 30, seed_text.centery),
                theme.OK,
                text_color=theme.PANEL,
            )
        y = self._draw_keycaps(surface, ("[", "]", "R", "D"), right, y + 17) + 29
        if self.ctx.leaderboard.enabled:
            draw_text(surface, fonts.normal, "Online leaderboard", (x, y), theme.TEXT_DIM)
            self._draw_keycaps(surface, ("B",), right, y)
            y += 26
        if self.challenge is not None:
            y = self._draw_challenge(surface, self.challenge, x, y, right)
        return y

    def _draw_keycaps(
        self, surface: pygame.Surface, keys: tuple[str, ...], right: int, y: int
    ) -> int:
        """Right-aligned row of key caps; returns ``y``."""
        font = self.ctx.fonts.label
        x = right - sum(keycap_width(font, k) + 4 for k in keys) + 4
        for key in keys:
            x = draw_keycap(surface, font, key, (x, y)).right + 4
        return y

    def _draw_challenge(
        self, surface: pygame.Surface, challenge: Challenge, x: int, y: int, right: int
    ) -> int:
        fonts = self.ctx.fonts
        draw_label(surface, fonts.label, "Challenge", (x, y), theme.OK)
        self._draw_keycaps(surface, ("I", "X"), right, y - 3)
        who = challenge.nickname or "a friend"
        draw_text(surface, fonts.bold, f"{who}  {challenge.distance_m:.1f} m", (x, y + 16))
        verified = self.challenge_verified
        mark, color = ("verified", theme.OK) if verified else ("unverified", theme.WARN)
        draw_text(surface, fonts.small, mark, (right, y + 18), color, anchor="topright")
        return y + 44

    def _divider(self, surface: pygame.Surface, x: int, y: int, width: int) -> int:
        pygame.draw.line(surface, theme.PANEL_EDGE, (x, y), (x + width, y))
        return y + 14

    def _draw_tool_card(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        fonts = self.ctx.fonts
        prims.rounded_rect(
            surface, card, (*theme.PANEL_RAISED, 255), 10, border=(*theme.PANEL_EDGE, 255)
        )
        tool = self.editor.tool
        icon = pygame.Rect(card.x + 14, card.y + 12, 24, 24)
        draw_tool_icon(surface, tool, icon, True)
        draw_text(
            surface,
            fonts.bold,
            tool.label,
            (icon.right + 10, icon.centery),
            theme.ACCENT,
            anchor="midleft",
        )
        y = icon.bottom + 8
        for line in wrap_text(fonts.small, tool.hint, card.width - 28):
            draw_text(surface, fonts.small, line, (card.x + 14, y), theme.TEXT)
            y += 18
        y = card.bottom - 3 * 26 - 6
        for hints in (
            [("RMB", "delete"), ("Wheel", "zoom")],
            [("Ctrl|Z", "undo"), ("Ctrl|Y", "redo")],
            [("Enter", "run"), ("V", "sound"), ("Esc", "quit")],
        ):
            draw_key_hints(surface, fonts, hints, (card.x + 14, y), theme.TEXT_DIM)
            y += 26


def draw_logo(surface: pygame.Surface, center: tuple[float, float]) -> None:
    """Small gear mark used next to the wordmark."""
    teeth = 8
    gear: list[tuple[float, float]] = []
    for k in range(teeth * 2):
        a = k * math.pi / teeth
        r = 13 if k % 2 == 0 else 10
        gear.append((center[0] + math.cos(a) * r, center[1] + math.sin(a) * r))
    prims.polygon(surface, gear, theme.ACCENT)
    prims.circle(surface, center, 5, theme.PANEL)
