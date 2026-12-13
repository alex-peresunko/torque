"""Build mode: edit the vehicle design, check budget and issues, save/load, start a run."""

from __future__ import annotations

import random
from collections.abc import Callable

import pygame

from torque.domain.design import VehicleDesign
from torque.domain.persistence import PersistenceError
from torque.domain.validation import Severity, has_errors
from torque.game.editor import LEFT, BuildEditor, Tool
from torque.game.render.camera import Camera
from torque.game.render.draw import draw_design
from torque.game.scenes.base import GameContext, Navigator, Scene
from torque.game.ui import theme
from torque.game.ui.widgets import Button, ListPicker, TextPrompt, draw_panel, draw_text, wrap_text

TOOLBAR_W = 210
PANEL_W = 300
_TOOL_KEYS = [
    pygame.K_1,
    pygame.K_2,
    pygame.K_3,
    pygame.K_4,
    pygame.K_5,
    pygame.K_6,
    pygame.K_7,
    pygame.K_8,
    pygame.K_9,
]
_PICK_PX = 14
_BUILTIN_PREFIX = "[starter] "

Modal = TextPrompt | ListPicker


def _ctrl(event: pygame.event.Event) -> bool:
    return bool(event.mod & (pygame.KMOD_CTRL | pygame.KMOD_META))


class BuildScene(Scene):
    def __init__(self, ctx: GameContext, nav: Navigator, design: VehicleDesign) -> None:
        super().__init__(ctx, nav)
        display = ctx.config.display
        self.width, self.height = display.width, display.height
        self.viewport = pygame.Rect(TOOLBAR_W, 0, self.width - TOOLBAR_W - PANEL_W, self.height)
        area = ctx.config.rules.build_area
        self.camera = Camera(
            (self.viewport.x, self.viewport.y, self.viewport.width, self.viewport.height),
            pixels_per_metre=min(
                (self.viewport.width - 60) / (area.max_x - area.min_x),
                (self.viewport.height - 200) / (area.max_y - area.min_y),
            ),
            center=((area.min_x + area.max_x) / 2, (area.min_y + area.max_y) / 2 - 0.3),
        )
        self.editor = BuildEditor(design, ctx.config.rules, ctx.catalog)
        self.seed = random.randrange(1, 100_000)
        self.modal: Modal | None = None
        self.status: tuple[str, theme.Color] | None = None
        self.tool_buttons: dict[Tool, Button] = {}
        self.buttons: list[Button] = []
        self._layout_buttons()

    # ---- layout --------------------------------------------------------------------------

    def _layout_buttons(self) -> None:
        y = 54
        for i, tool in enumerate(Tool):
            button = Button(
                pygame.Rect(12, y, TOOLBAR_W - 24, 32),
                tool.label,
                self._tool_setter(tool),
                hotkey_hint=str(i + 1),
            )
            self.tool_buttons[tool] = button
            self.buttons.append(button)
            y += 38
        y += 14
        actions: list[tuple[str, str, Callable[[], None]]] = [
            ("New", "^N", self._new),
            ("Load", "^O", self._open_load),
            ("Save", "^S", self._open_save),
            ("Undo", "^Z", self.editor.undo),
            ("Grid snap", "G", self._toggle_snap),
        ]
        for label, hint, action in actions:
            self.buttons.append(
                Button(pygame.Rect(12, y, TOOLBAR_W - 24, 30), label, action, hotkey_hint=hint)
            )
            y += 36
        self.run_button = Button(
            pygame.Rect(12, self.height - 62, TOOLBAR_W - 24, 46),
            "RUN  ▶",
            self._run,
            hotkey_hint="Enter",
        )
        self.buttons.append(self.run_button)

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

    def _run(self) -> None:
        if has_errors(self.editor.issues):
            self._say("Fix the errors listed on the right first.", theme.ERROR)
            return
        self.nav.open_run(self.editor.design, self.seed)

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
            return
        pos = getattr(event, "pos", None)
        if event.type == pygame.MOUSEWHEEL:
            self.camera.zoom(1.1**event.y, pygame.mouse.get_pos())
            return
        if pos is None:
            return
        wx, wy = self.camera.screen_to_world(*pos)
        pick = _PICK_PX / self.camera.ppm
        if event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
            if self.viewport.collidepoint(pos):
                self.editor.pointer_down(wx, wy, event.button, pick)
        elif event.type == pygame.MOUSEMOTION:
            self.editor.pointer_move(wx, wy)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == LEFT:
            self.editor.pointer_up(wx, wy, event.button, pick)
        if self.editor.message:
            self._say(self.editor.message, theme.WARN)

    def _handle_key(self, event: pygame.event.Event) -> None:
        key = event.key
        if _ctrl(event):
            ctrl_actions: dict[int, Callable[[], None]] = {
                pygame.K_z: self.editor.redo if event.mod & pygame.KMOD_SHIFT else self.editor.undo,
                pygame.K_y: self.editor.redo,
                pygame.K_s: self._open_save,
                pygame.K_o: self._open_load,
                pygame.K_n: self._new,
            }
            if key in ctrl_actions:
                ctrl_actions[key]()
            return
        if key in _TOOL_KEYS:
            self.editor.tool = list(Tool)[_TOOL_KEYS.index(key)]
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self._run()
        elif key == pygame.K_g:
            self._toggle_snap()
        elif key == pygame.K_LEFTBRACKET:
            self.seed = max(1, self.seed - 1)
        elif key == pygame.K_RIGHTBRACKET:
            self.seed += 1
        elif key == pygame.K_r:
            self.seed = random.randrange(1, 100_000)
        elif key == pygame.K_ESCAPE:
            self.nav.quit()

    def update(self, dt: float) -> None:
        for tool, button in self.tool_buttons.items():
            button.active = tool is self.editor.tool

    # ---- drawing -------------------------------------------------------------------------

    def draw(self, surface: pygame.Surface) -> None:
        surface.fill(theme.BUILD_BG)
        self._draw_workspace(surface)
        self._draw_toolbar(surface)
        self._draw_panel(surface)
        if self.status is not None:
            text, color = self.status
            draw_text(
                surface,
                self.ctx.fonts.normal,
                text,
                (self.viewport.x + 16, self.height - 34),
                color,
            )
        if self.modal is not None:
            self.modal.draw(surface, self.ctx.fonts)

    def _draw_workspace(self, surface: pygame.Surface) -> None:
        cam = self.camera
        area = self.ctx.config.rules.build_area
        surface.set_clip(self.viewport)
        x0, y0 = cam.world_to_screen(area.min_x, area.max_y)
        x1, y1 = cam.world_to_screen(area.max_x, area.min_y)
        area_rect = pygame.Rect(round(x0), round(y0), round(x1 - x0), round(y1 - y0))
        pygame.draw.rect(surface, theme.BUILD_AREA, area_rect)
        if self.editor.snap:
            g = self.editor.grid_m
            steps_x = round((area.max_x - area.min_x) / g)
            steps_y = round((area.max_y - area.min_y) / g)
            for i in range(steps_x + 1):
                sx, _ = cam.world_to_screen(area.min_x + i * g, 0)
                pygame.draw.line(surface, theme.BUILD_GRID, (sx, y0), (sx, y1))
            for j in range(steps_y + 1):
                _, sy = cam.world_to_screen(0, area.min_y + j * g)
                pygame.draw.line(surface, theme.BUILD_GRID, (x0, sy), (x1, sy))
        pygame.draw.rect(surface, theme.BUILD_AREA_EDGE, area_rect, 1)
        gx0, gy = cam.world_to_screen(area.min_x - 2, 0)
        gx1, _ = cam.world_to_screen(area.max_x + 2, 0)
        pygame.draw.line(surface, theme.GROUND_LINE, (gx0, gy), (gx1, gy), 3)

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
            pygame.draw.line(surface, color, a, b, 3)
            draw_text(
                surface,
                self.ctx.fonts.small,
                f"{preview.length:.2f} m",
                (b[0] + 12, b[1] - 18),
                color,
            )
        surface.set_clip(None)

    def _draw_toolbar(self, surface: pygame.Surface) -> None:
        rect = pygame.Rect(0, 0, TOOLBAR_W, self.height)
        pygame.draw.rect(surface, theme.PANEL, rect)
        pygame.draw.line(surface, theme.PANEL_EDGE, rect.topright, rect.bottomright)
        draw_text(surface, self.ctx.fonts.large, "TORQUE", (16, 14), theme.ACCENT)
        for button in self.buttons:
            button.draw(surface, self.ctx.fonts.normal)
        snap_state = "on" if self.editor.snap else "off"
        draw_text(
            surface,
            self.ctx.fonts.small,
            f"grid {snap_state}",
            (16, self.run_button.rect.y - 26),
            theme.TEXT_DIM,
        )

    def _draw_panel(self, surface: pygame.Surface) -> None:
        fonts = self.ctx.fonts
        rect = pygame.Rect(self.width - PANEL_W, 0, PANEL_W, self.height)
        pygame.draw.rect(surface, theme.PANEL, rect)
        pygame.draw.line(surface, theme.PANEL_EDGE, rect.topleft, rect.bottomleft)
        x, y = rect.x + 16, 16
        inner = PANEL_W - 32
        design = self.editor.design
        draw_text(surface, fonts.large, design.name, (x, y))
        y += 40

        budget = self.ctx.config.rules.budget
        cost = design.cost(self.ctx.catalog)
        draw_text(surface, fonts.normal, f"Budget  {cost} / {budget}", (x, y))
        y += 24
        bar = pygame.Rect(x, y, inner, 12)
        pygame.draw.rect(surface, theme.BUTTON, bar, border_radius=3)
        fill = bar.copy()
        fill.width = round(bar.width * min(1.0, cost / budget))
        pygame.draw.rect(surface, theme.ERROR if cost > budget else theme.OK, fill, border_radius=3)
        y += 22
        draw_text(surface, fonts.normal, f"Mass    {design.mass(self.ctx.catalog):.0f} kg", (x, y))
        y += 24
        best = self.ctx.scores.best(design.name, self.seed)
        draw_text(surface, fonts.normal, f"Seed    {self.seed}", (x, y))
        y += 22
        draw_text(surface, fonts.small, "[ / ]: change seed    R: random", (x, y), theme.TEXT_DIM)
        y += 22
        best_text = f"{best.distance_m:.1f} m" if best else "—"
        draw_text(surface, fonts.normal, f"Best    {best_text}", (x, y))
        y += 36

        draw_text(surface, fonts.normal, "Issues", (x, y), theme.TEXT_DIM)
        y += 24
        issues = self.editor.issues
        if not issues:
            draw_text(surface, fonts.normal, "Ready to run!", (x, y), theme.OK)
            y += 24
        for issue in issues:
            color = theme.ERROR if issue.severity is Severity.ERROR else theme.WARN
            for line in wrap_text(fonts.small, "• " + issue.message, inner):
                draw_text(surface, fonts.small, line, (x, y), color)
                y += 18
            y += 4

        y = max(y + 16, self.height - 210)
        draw_panel(surface, pygame.Rect(x - 6, y - 6, inner + 12, 196), 160)
        draw_text(surface, fonts.normal, self.editor.tool.label, (x, y), theme.ACCENT)
        y += 24
        for line in wrap_text(fonts.small, self.editor.tool.hint, inner):
            draw_text(surface, fonts.small, line, (x, y), theme.TEXT)
            y += 18
        y += 8
        for line in (
            "Right-click: delete",
            "Wheel: zoom   Ctrl+Z / Ctrl+Y: undo/redo",
            "Esc: quit",
        ):
            draw_text(surface, fonts.small, line, (x, y), theme.TEXT_DIM)
            y += 18
