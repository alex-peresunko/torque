"""Minimal immediate-mode-ish widgets: panels, buttons, key caps, a text prompt, a list picker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import pygame

from torque.game.render.canvas import Anchor, Canvas, as_rect
from torque.game.ui import theme

PANEL_RADIUS = 10


def draw_panel(
    canvas: Canvas,
    rect: pygame.Rect,
    alpha: int = 235,
    *,
    radius: int = PANEL_RADIUS,
    shadow: bool = True,
) -> None:
    """Dark glass card with a soft drop shadow and a hairline border."""
    if shadow:
        canvas.drop_shadow(rect, radius, blur=14, offset=(0, 5), alpha=min(140, alpha // 2))
    canvas.rounded_rect(
        rect,
        (*theme.PANEL, alpha),
        radius,
        border=(*theme.PANEL_EDGE, min(255, alpha)),
    )


def draw_side_panel(
    canvas: Canvas, rect: pygame.Rect, *, lit_edge: Literal["left", "right"]
) -> None:
    """A full-height glass panel over the scene, its inner edge catching the light."""
    x0, x1 = float(rect.left), float(rect.right)
    top, bottom = float(rect.top), float(rect.bottom)
    canvas.gradient_strip(
        [(x0, top), (x1, top)],
        [(x0, bottom), (x1, bottom)],
        (*theme.PANEL_RAISED, 228),
        (*theme.shade(theme.PANEL, 0.7), 244),
    )
    x = x1 - 1 if lit_edge == "right" else x0
    if not canvas.rich:
        canvas.hairline((x, top), (x, bottom), theme.PANEL_EDGE)
        return
    middle = (top + bottom) / 2
    for y0, y1, a0, a1 in ((top, middle, 40, 190), (middle, bottom, 190, 30)):
        canvas.gradient_strip(
            [(x, y0), (x + 1, y0)],
            [(x, y1), (x + 1, y1)],
            (*theme.PANEL_GLINT, a0),
            (*theme.PANEL_GLINT, a1),
        )


def draw_raised(
    canvas: Canvas,
    rect: pygame.Rect,
    fill: theme.Color,
    radius: int,
    *,
    border: theme.RGBA | None = None,
) -> None:
    """A softly domed plate: lighter toward the top, with a thin lit rim."""
    canvas.rounded_gradient(rect, theme.shade(fill, 1.09), theme.shade(fill, 0.84), radius)
    canvas.rect_outline(rect, border or (*theme.PANEL_GLINT, 46), 1, radius)


def draw_text(
    canvas: Canvas,
    font: pygame.font.Font,
    text: str,
    pos: tuple[float, float],
    color: theme.Color = theme.TEXT,
    *,
    center: bool = False,
    anchor: Anchor = "topleft",
) -> pygame.Rect:
    if center:
        anchor = "center"
    return canvas.text(font, text, pos, color, anchor=anchor)


def wrap_text(font: pygame.font.Font, text: str, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if font.size(candidate)[0] <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def draw_label(
    canvas: Canvas,
    font: pygame.font.Font,
    text: str,
    pos: tuple[float, float],
    color: theme.Color = theme.TEXT_DIM,
) -> pygame.Rect:
    """Small upper-case section label with a little letter spacing."""
    x, y = pos
    start = x
    height = 0
    for ch in text.upper():
        glyph = canvas.text(font, ch, (round(x), round(y)), color)
        x += glyph.width + 1
        height = max(height, glyph.height)
    return pygame.Rect(round(start), round(y), round(x - start), height)


def spaced_width(font: pygame.font.Font, text: str, gap: float) -> float:
    """Width of ``text`` with ``gap`` px between its letters."""
    return sum(font.size(ch)[0] for ch in text) + gap * max(0, len(text) - 1)


def draw_spaced(
    canvas: Canvas,
    font: pygame.font.Font,
    text: str,
    midtop: tuple[float, float],
    *,
    color: theme.Color,
    gap: float,
) -> None:
    """A centred line of ``text`` with ``gap`` px of air between the letters."""
    x = midtop[0] - spaced_width(font, text, gap) / 2
    for ch in text:
        canvas.text(font, ch, (x, midtop[1]), color)
        x += font.size(ch)[0] + gap


def keycap_width(font: pygame.font.Font, key: str) -> int:
    return max(20, font.size(key)[0] + 12)


def draw_keycap(
    canvas: Canvas,
    font: pygame.font.Font,
    key: str,
    pos: tuple[float, float],
    *,
    color: theme.Color = theme.KEYCAP,
    text_color: theme.Color = theme.TEXT,
    height: int = 20,
) -> pygame.Rect:
    """A small key-cap chip (``pos`` is its top-left). Returns its rect."""
    rect = pygame.Rect(round(pos[0]), round(pos[1]), keycap_width(font, key), height)
    canvas.rounded_rect(rect.move(0, 2), (*theme.shade(color, 0.6), 255), 5)
    canvas.rounded_rect(rect, (*color, 255), 5, border=(*theme.KEYCAP_EDGE, 255))
    draw_text(canvas, font, key, rect.center, text_color, center=True)
    return rect


def draw_key_hints(
    canvas: Canvas,
    fonts: theme.Fonts,
    hints: list[tuple[str, str]],
    pos: tuple[float, float],
    color: theme.Color = theme.TEXT,
) -> int:
    """A row of ``[key] action`` hints. Returns the x after the last one."""
    x, y = pos
    for keys, action in hints:
        for k in keys.split("|"):
            rect = draw_keycap(canvas, fonts.label, k, (x, y))
            x = rect.right + 4
        r = draw_text(canvas, fonts.small, action, (x + 2, y + 10), color, anchor="midleft")
        x = r.right + 18
    return round(x)


def key_hints_width(fonts: theme.Fonts, hints: list[tuple[str, str]]) -> int:
    """Width of the row :func:`draw_key_hints` would draw, without drawing it."""
    x = 0
    for keys, action in hints:
        for k in keys.split("|"):
            x += keycap_width(fonts.label, k) + 4
        x += 2 + fonts.small.size(action)[0] + 18
    return x


def draw_pill(
    canvas: Canvas,
    font: pygame.font.Font,
    text: str,
    center: tuple[float, float],
    fill: theme.Color,
    *,
    text_color: theme.Color = theme.TEXT,
    alpha: int = 255,
    pad: tuple[int, int] = (10, 4),
) -> pygame.Rect:
    w, h = font.size(text)
    rect = pygame.FRect(0, 0, w + 2 * pad[0], h + 2 * pad[1])
    rect.center = center  # fractional: pills on moving things glide on the GPU canvas
    canvas.rounded_rect(rect, (*fill, alpha), round(rect.height) // 2)
    draw_text(canvas, font, text, rect.center, text_color, center=True)
    return as_rect(rect)


def draw_meter(
    canvas: Canvas,
    rect: pygame.Rect,
    fraction: float,
    color: theme.Color,
    *,
    segments: int = 0,
    track: theme.Color = theme.BUTTON,
) -> None:
    """Rounded progress bar, optionally split into segments."""
    radius = rect.height // 2
    canvas.rounded_rect(rect, (*track, 255), radius)
    fraction = max(0.0, min(1.0, fraction))
    if fraction > 0:
        fill = rect.copy()
        fill.width = max(rect.height, round(rect.width * fraction))
        canvas.rounded_rect(fill, (*color, 255), radius)
        shine = pygame.Rect(fill.x + radius, fill.y + 2, max(0, fill.width - 2 * radius), 2)
        if shine.width > 0:
            canvas.rounded_rect(shine, (255, 255, 255, 70), 1)
    if segments > 1:
        for i in range(1, segments):
            x = rect.x + rect.width * i / segments
            canvas.hairline((x, rect.y), (x, rect.bottom - 1), theme.PANEL, 2)


IconPainter = Callable[[Canvas, pygame.Rect, bool], None]


@dataclass(eq=False)
class Button:
    rect: pygame.Rect
    label: str
    on_click: Callable[[], None]
    hotkey_hint: str = ""
    active: bool = False
    tooltip: str = ""
    icon: IconPainter | None = None
    primary: bool = False
    disabled: bool = False
    centered: bool = False
    tile: bool = False
    """Draw as a square-ish tile: icon on top, label underneath, hotkey in the corner."""

    def handle_event(self, event: pygame.event.Event) -> bool:
        if (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and self.rect.collidepoint(event.pos)
        ):
            self.on_click()
            return True
        return False

    def draw(self, canvas: Canvas, fonts: theme.Fonts) -> None:
        hovered = self.rect.collidepoint(pygame.mouse.get_pos())
        radius = 8
        if self.primary:
            base = theme.BUTTON_HOVER if self.disabled else theme.ACCENT
            if hovered and not self.disabled:
                base = theme.shade(base, 1.12)
            canvas.drop_shadow(self.rect, radius, blur=10, offset=(0, 4), alpha=90)
            if not self.disabled:
                canvas.glow(self.rect.center, round(self.rect.width * 0.62), theme.ACCENT, 60)
            rim = (*theme.shade(base, 1.45), 200)
            draw_raised(canvas, self.rect, base, radius, border=rim)
            text_color = theme.TEXT_DIM if self.disabled else theme.PANEL
            draw_text(canvas, fonts.large, self.label, self.rect.center, text_color, center=True)
            if self.hotkey_hint:
                draw_text(
                    canvas,
                    fonts.label,
                    self.hotkey_hint.upper(),
                    (self.rect.right - 12, self.rect.centery),
                    theme.shade(text_color, 0.75) if not self.disabled else theme.TEXT_FAINT,
                    anchor="midright",
                )
            return

        if self.active:
            canvas.drop_shadow(self.rect, radius, blur=8, offset=(0, 2), alpha=80)
            lit = theme.lerp_color(theme.BUTTON, theme.ACCENT, 0.26)
            draw_raised(canvas, self.rect, lit, radius, border=(*theme.ACCENT, 235))
        elif hovered:
            draw_raised(
                canvas, self.rect, theme.BUTTON_HOVER, radius, border=(*theme.PANEL_GLINT, 130)
            )
        else:
            draw_raised(canvas, self.rect, theme.BUTTON, radius)
        if self.tile:
            self._draw_tile(canvas, fonts)
            return
        x = self.rect.x + 10
        if self.icon is not None:
            box = pygame.Rect(0, 0, 24, 24)
            box.midleft = (x, self.rect.centery)
            self.icon(canvas, box, self.active)
            x = box.right + 10
        text_color = theme.ACCENT if self.active else theme.TEXT
        if self.centered:
            draw_text(canvas, fonts.large, self.label, self.rect.center, text_color, center=True)
            return
        font = fonts.bold if self.active else fonts.normal
        draw_text(canvas, font, self.label, (x, self.rect.centery), text_color, anchor="midleft")
        if self.hotkey_hint:
            width = keycap_width(fonts.label, self.hotkey_hint)
            draw_keycap(
                canvas,
                fonts.label,
                self.hotkey_hint,
                (self.rect.right - width - 8, self.rect.centery - 10),
                color=theme.ACCENT_DARK if self.active else theme.KEYCAP,
            )

    def _draw_tile(self, canvas: Canvas, fonts: theme.Fonts) -> None:
        r = self.rect
        if self.icon is not None:
            side = max(14, min(30, r.height - 22))  # shrinks on short tiles, clear of the label
            box = pygame.Rect(0, 0, side, side)
            box.center = (r.centerx, r.y + 5 + side // 2)
            self.icon(canvas, box, self.active)
        text_color = theme.ACCENT if self.active else theme.TEXT_DIM
        draw_text(
            canvas,
            fonts.label,
            self.label,
            (r.centerx, r.bottom - 7),
            text_color,
            anchor="midbottom",
        )
        if self.hotkey_hint:
            draw_text(
                canvas,
                fonts.label,
                self.hotkey_hint,
                (r.right - 5, r.y + 3),
                theme.ACCENT if self.active else theme.TEXT_FAINT,
                anchor="topright",
            )


def _modal_card(canvas: Canvas, rect: pygame.Rect) -> None:
    canvas.fill_rect(canvas.get_rect(), (6, 10, 20, 120))
    draw_panel(canvas, rect, 250, radius=14)


class TextPrompt:
    """Modal single-line text entry. Enter confirms, Esc cancels."""

    def __init__(
        self,
        title: str,
        initial: str,
        on_done: Callable[[str | None], None],
        max_length: int = 32,
    ) -> None:
        self.title = title
        self.text = initial
        self.on_done = on_done
        self.max_length = max_length

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.on_done(self.text.strip() or None)
            elif event.key == pygame.K_ESCAPE:
                self.on_done(None)
            elif event.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
        elif event.type == pygame.TEXTINPUT and len(self.text) < self.max_length:
            self.text += event.text

    def draw(self, canvas: Canvas, fonts: theme.Fonts) -> None:
        rect = pygame.Rect(0, 0, 440, 160)
        rect.center = canvas.get_rect().center
        _modal_card(canvas, rect)
        draw_text(canvas, fonts.large, self.title, (rect.x + 22, rect.y + 18))
        box = pygame.Rect(rect.x + 22, rect.y + 58, rect.width - 44, 40)
        canvas.rounded_rect(
            box, (*theme.BUTTON, 255), 8, border=(*theme.ACCENT, 255), border_width=2
        )
        text_rect = draw_text(
            canvas, fonts.large, self.text, (box.x + 12, box.centery), anchor="midleft"
        )
        if pygame.time.get_ticks() // 500 % 2:
            canvas.hairline(
                (text_rect.right + 2, box.y + 10),
                (text_rect.right + 2, box.bottom - 10),
                theme.ACCENT,
                2,
            )
        draw_key_hints(
            canvas,
            fonts,
            [("Enter", "save"), ("Esc", "cancel")],
            (rect.x + 22, rect.bottom - 40),
            theme.TEXT_DIM,
        )


class ConfirmPrompt:
    """Modal yes/no question. Enter or Y says yes; Esc, N or a click outside says no."""

    def __init__(self, title: str, message: str, yes: str, on_done: Callable[[bool], None]) -> None:
        self.title = title
        self.message = message
        self.yes = yes
        self.on_done = on_done
        self.rect = pygame.Rect(0, 0, 440, 150)

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_y):
                self.on_done(True)
            elif event.key in (pygame.K_ESCAPE, pygame.K_n):
                self.on_done(False)
        elif event.type == pygame.MOUSEBUTTONDOWN and not self.rect.collidepoint(event.pos):
            self.on_done(False)

    def draw(self, canvas: Canvas, fonts: theme.Fonts) -> None:
        self.rect.center = canvas.get_rect().center
        _modal_card(canvas, self.rect)
        draw_text(canvas, fonts.large, self.title, (self.rect.x + 22, self.rect.y + 18))
        draw_text(
            canvas, fonts.normal, self.message, (self.rect.x + 22, self.rect.y + 62), theme.TEXT_DIM
        )
        draw_key_hints(
            canvas,
            fonts,
            [("Enter", self.yes), ("Esc", "cancel")],
            (self.rect.x + 22, self.rect.bottom - 40),
            theme.TEXT_DIM,
        )


class ListPicker:
    """Modal list. Click or Enter picks an item, Up/Down moves, the wheel scrolls, Esc
    cancels."""

    ROW = 34
    MAX_ROWS = 12

    def __init__(self, title: str, items: list[str], on_done: Callable[[str | None], None]) -> None:
        self.title = title
        self.items = items
        self.on_done = on_done
        self.index = 0
        self.top = 0
        """First item in view, when there are more than fit."""
        rows = min(self.MAX_ROWS, max(1, len(items)))
        self.rect = pygame.Rect(0, 0, 440, 112 + self.ROW * rows)

    def _select(self, index: int) -> None:
        self.index = index % len(self.items)
        # scroll just enough to keep the selection in view
        self.top = min(self.index, max(self.top, self.index - self.MAX_ROWS + 1))

    def _scroll(self, rows: int) -> None:
        self.top = max(0, min(len(self.items) - self.MAX_ROWS, self.top + rows))

    def _in_view(self) -> list[tuple[int, str, pygame.Rect]]:
        """Each item on screen: its index, text and row."""
        shown = self.items[self.top : self.top + self.MAX_ROWS]
        return [(self.top + i, item, self._row_rect(i)) for i, item in enumerate(shown)]

    def _row_rect(self, i: int) -> pygame.Rect:
        return pygame.Rect(
            self.rect.x + 14, self.rect.y + 58 + i * self.ROW, self.rect.width - 28, self.ROW - 4
        )

    def handle_event(self, event: pygame.event.Event) -> None:
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.on_done(None)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.items:
                self.on_done(self.items[self.index])
            elif event.key == pygame.K_DOWN and self.items:
                self._select(self.index + 1)
            elif event.key == pygame.K_UP and self.items:
                self._select(self.index - 1)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for _i, item, row in self._in_view():
                if row.collidepoint(event.pos):
                    self.on_done(item)
                    return
            if not self.rect.collidepoint(event.pos):
                self.on_done(None)
        elif event.type == pygame.MOUSEWHEEL:
            self._scroll(-event.y)

    def draw(self, canvas: Canvas, fonts: theme.Fonts) -> None:
        self.rect.center = canvas.get_rect().center
        _modal_card(canvas, self.rect)
        draw_text(canvas, fonts.large, self.title, (self.rect.x + 22, self.rect.y + 18))
        if len(self.items) > self.MAX_ROWS:
            track = pygame.Rect(self.rect.right - 10, self.rect.y + 58, 4, self.ROW * self.MAX_ROWS)
            canvas.rounded_rect(track, (*theme.BUTTON, 255), 2)
            thumb = track.copy()
            thumb.height = track.height * self.MAX_ROWS // len(self.items)
            thumb.y += track.height * self.top // len(self.items)
            canvas.rounded_rect(thumb, (*theme.TEXT_FAINT, 255), 2)
        if not self.items:
            draw_text(
                canvas,
                fonts.normal,
                "Nothing saved yet",
                (self.rect.x + 22, self.rect.y + 64),
                theme.TEXT_DIM,
            )
        mouse = pygame.mouse.get_pos()
        for i, item, row in self._in_view():
            selected = i == self.index
            if selected:
                canvas.rounded_rect(row, (*theme.ACCENT, 40), 7, border=(*theme.ACCENT, 180))
            elif row.collidepoint(mouse):
                canvas.rounded_rect(row, (*theme.BUTTON_HOVER, 255), 7)
            builtin = item.startswith("[")
            label = item.split("] ", 1)[1] if builtin and "] " in item else item
            draw_text(
                canvas,
                fonts.bold if selected else fonts.normal,
                label,
                (row.x + 12, row.centery),
                theme.ACCENT if selected else theme.TEXT,
                anchor="midleft",
            )
            if builtin:
                tag = item[1:].split("]", 1)[0]
                draw_pill(
                    canvas,
                    fonts.label,
                    tag.upper(),
                    (row.right - 44, row.centery),
                    theme.KEYCAP,
                    text_color=theme.TEXT_DIM,
                    pad=(8, 2),
                )
        draw_key_hints(
            canvas,
            fonts,
            [("Up|Dn", "choose"), ("Enter", "load"), ("Esc", "cancel")],
            (self.rect.x + 22, self.rect.bottom - 40),
            theme.TEXT_DIM,
        )
