"""The settings window: volume, sound on/off and every shortcut. Opens over either scene."""

from __future__ import annotations

from collections.abc import Callable

import pygame

from torque.domain.settings import SettingsRepository
from torque.game.audio.mixer import Audio
from torque.game.keymap import BINDINGS, Binding, Group, Keymap, key_label
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.game.ui.widgets import (
    Button,
    draw_key_hints,
    draw_keycap,
    draw_label,
    draw_meter,
    draw_panel,
    draw_text,
    keycap_width,
)

_SIZE = (680, 624)
_ROW = 24
_TOP = 102
_PAD = 22
_VOLUME_STEP = 0.05


def key_name(key: int) -> str:
    """The keymap's name for a pygame key."""
    return pygame.key.name(key).upper()


def key_code(name: str) -> int | None:
    """The pygame key for a keymap name, if there is one."""
    try:
        return pygame.key.key_code(name.lower())
    except ValueError, pygame.error:
        return None


class SettingsPanel:
    """Modal. Changes apply and are saved at once; ``on_change`` lets the scene redo its hints.
    ``size`` is the canvas's: the GPU window is not one ``pygame.display`` knows about."""

    def __init__(
        self,
        audio: Audio,
        keymap: Keymap,
        repo: SettingsRepository,
        *,
        size: tuple[int, int],
        on_change: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        self.audio = audio
        self.keymap = keymap
        self.repo = repo
        self.on_change = on_change
        self.on_close = on_close
        self.rect = pygame.Rect((0, 0), _SIZE)
        self.waiting: Binding | None = None
        """The shortcut whose new key is being asked for."""
        self.message = ""
        self._dragging = False
        self.sound_button = Button(pygame.Rect(0, 0, 110, 28), "", self._toggle_sound)
        self.reset_button = Button(pygame.Rect(0, 0, 120, 26), "Reset keys", self._reset)
        self._place(size)

    # ---- layout --------------------------------------------------------------------------

    def _place(self, size: tuple[int, int]) -> None:
        self.rect.center = (size[0] // 2, size[1] // 2)
        r = self.rect
        self.sound_button.rect.topright = (r.right - _PAD, r.y + 54)
        self.reset_button.rect.bottomright = (r.right - _PAD, r.bottom - 8)
        self.slider = pygame.Rect(r.x + 100, r.y + 58, r.width - 100 - 210, 20)
        self.headings: list[tuple[str, int, int]] = []
        self.rows: list[tuple[Binding, pygame.Rect]] = []
        width = (r.width - 3 * _PAD) // 2
        columns = ((Group.RUN, Group.BOTH, Group.BUILD), (Group.TOOL,))
        for i, groups in enumerate(columns):
            x, y = r.x + _PAD + i * (width + _PAD), r.y + _TOP
            for group in groups:
                self.headings.append((group.value, x, y + 6))
                y += _ROW
                for binding in BINDINGS:
                    if binding.group is group:
                        self.rows.append((binding, pygame.Rect(x, y, width, _ROW - 2)))
                        y += _ROW

    # ---- changes -------------------------------------------------------------------------

    def _saved(self, ok: bool) -> None:
        if not ok:
            self.message = "Could not save the settings."

    def _toggle_sound(self) -> None:
        self.audio.toggle_mute()
        self._saved(self.repo.update(muted=self.audio.muted))
        self.audio.play("click", 0.8)

    def _set_volume(self, volume: float, *, save: bool = True) -> None:
        self.audio.set_volume(volume)
        if save:
            self._saved(self.repo.update(volume=self.audio.level))
            self.audio.play("click", 0.8)  # hear the new level

    def _reset(self) -> None:
        self.keymap.reset()
        self.message = "All keys are back to normal."
        self._keys_changed()

    def _keys_changed(self) -> None:
        self._saved(self.repo.update(keys=self.keymap.changes))
        self.on_change()

    def _rebind(self, binding: Binding, key: int) -> None:
        self.waiting = None
        name = key_name(key)
        if name == self.keymap.key(binding.id):
            return
        if key_code(name) == key and self.keymap.rebind(binding.id, name):
            self.message = f"{binding.label}: {key_label(name)}"
            self._keys_changed()
            self.audio.play("confirm")
        else:
            self.message = f"{key_label(name) or 'That key'} can't be used for this."
            self.audio.play("error")

    # ---- events --------------------------------------------------------------------------

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN:
            self._handle_key(event.key)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._handle_click(event)
        elif event.type == pygame.MOUSEMOTION and self._dragging:
            self._drag(event.pos[0], save=False)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self._dragging:
            self._dragging = False
            self._drag(event.pos[0], save=True)

    def _handle_key(self, key: int) -> None:
        if self.waiting is not None:
            if key == pygame.K_ESCAPE:
                self.waiting = None
            else:
                self._rebind(self.waiting, key)
        elif key in (pygame.K_ESCAPE, pygame.K_F2, pygame.K_RETURN, pygame.K_KP_ENTER):
            self.on_close()
        elif key == pygame.K_LEFT:
            self._set_volume(self.audio.level - _VOLUME_STEP)
        elif key == pygame.K_RIGHT:
            self._set_volume(self.audio.level + _VOLUME_STEP)

    def _handle_click(self, event: pygame.event.Event) -> None:
        self.waiting = None
        self.message = ""
        if self.sound_button.handle_event(event) or self.reset_button.handle_event(event):
            return
        if self.slider.inflate(16, 8).collidepoint(event.pos):
            self._dragging = True
            self._drag(event.pos[0], save=False)
            return
        for binding, row in self.rows:
            if row.collidepoint(event.pos):
                self.waiting = binding
                return
        if not self.rect.collidepoint(event.pos):
            self.on_close()

    def _drag(self, x: int, *, save: bool) -> None:
        self._set_volume((x - self.slider.x) / self.slider.width, save=save)

    # ---- drawing -------------------------------------------------------------------------

    def draw(self, canvas: Canvas, fonts: theme.Fonts) -> None:
        self._place(canvas.get_size())
        r = self.rect
        canvas.fill_rect(canvas.get_rect(), (6, 10, 20, 120))
        draw_panel(canvas, r, 250, radius=14)
        draw_text(canvas, fonts.large, "Settings", (r.x + _PAD, r.y + 16))

        mid = self.slider.centery
        draw_text(canvas, fonts.normal, "Volume", (r.x + _PAD, mid), anchor="midleft")
        level = self.audio.level
        color = theme.TEXT_FAINT if self.audio.muted else theme.ACCENT
        bar = pygame.Rect(self.slider.x, mid - 4, self.slider.width, 8)
        draw_meter(canvas, bar, level, color)
        canvas.circle((bar.x + bar.width * level, mid), 8, theme.TEXT)
        percent = (self.slider.right + 14, mid)
        draw_text(canvas, fonts.normal, f"{level * 100:.0f}%", percent, anchor="midleft")
        self.sound_button.label = "Sound: off" if self.audio.muted else "Sound: on"
        self.sound_button.draw(canvas, fonts)

        for title, x, y in self.headings:
            draw_label(canvas, fonts.label, title, (x, y))
        mouse = pygame.mouse.get_pos()
        for binding, row in self.rows:
            waiting = binding is self.waiting
            if waiting:
                canvas.rounded_rect(row, (*theme.ACCENT, 40), 6, border=(*theme.ACCENT, 180))
            elif row.collidepoint(mouse):
                canvas.rounded_rect(row, (*theme.BUTTON_HOVER, 255), 6)
            left = (row.x + 8, row.centery)
            draw_text(canvas, fonts.small, binding.label, left, anchor="midleft")
            cap = "press a key" if waiting else self.keymap.label(binding.id)
            changed = self.keymap.key(binding.id) != binding.default
            draw_keycap(
                canvas,
                fonts.label,
                cap,
                (row.right - 6 - keycap_width(fonts.label, cap), row.y + 2),
                color=theme.ACCENT_DARK if waiting or changed else theme.KEYCAP,
                height=17,
            )
        foot = (r.x + _PAD, r.bottom - 32)
        if self.message:
            draw_text(canvas, fonts.small, self.message, (foot[0], foot[1] + 2), theme.ACCENT)
        else:
            hints = [("Click", "change a key"), ("Left|Right", "volume"), ("Esc", "close")]
            draw_key_hints(canvas, fonts, hints, foot, theme.TEXT_DIM)
        self.reset_button.draw(canvas, fonts)


def draw_sliders_icon(canvas: Canvas, rect: pygame.Rect, _active: bool) -> None:
    """Three sliders: the settings button."""
    for i, share in enumerate((0.7, 0.3, 0.55)):
        y = rect.centery + (i - 1) * 7
        canvas.line((rect.x + 2, y), (rect.right - 2, y), 2, theme.TEXT_DIM)
        canvas.circle((rect.x + 2 + (rect.width - 4) * share, y), 3, theme.TEXT)
