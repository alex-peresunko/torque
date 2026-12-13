"""Minimal immediate-mode-ish widgets: panels, buttons, key caps, a text prompt, a list picker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pygame

from torque.game.render import prims
from torque.game.ui import theme

PANEL_RADIUS = 10


def draw_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    alpha: int = 235,
    *,
    radius: int = PANEL_RADIUS,
    shadow: bool = True,
) -> None:
    """Dark glass card with a soft drop shadow and a hairline border."""
    if shadow:
        prims.drop_shadow(surface, rect, radius, blur=14, offset=(0, 5), alpha=min(140, alpha // 2))
    prims.rounded_rect(
        surface,
        rect,
        (*theme.PANEL, alpha),
        radius,
        border=(*theme.PANEL_EDGE, min(255, alpha)),
    )


def draw_text(
    surface: pygame.Surface,
    font: pygame.font.Font,
    text: str,
    pos: tuple[float, float],
    color: theme.Color = theme.TEXT,
    *,
    center: bool = False,
    anchor: str = "topleft",
) -> pygame.Rect:
    image = font.render(text, True, color)
    rect = image.get_rect()
    if center:
        anchor = "center"
    setattr(rect, anchor, (round(pos[0]), round(pos[1])))
    surface.blit(image, rect)
    return rect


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
    surface: pygame.Surface,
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
        image = font.render(ch, True, color)
        surface.blit(image, (round(x), round(y)))
        x += image.get_width() + 1
        height = max(height, image.get_height())
    return pygame.Rect(round(start), round(y), round(x - start), height)


def keycap_width(font: pygame.font.Font, key: str) -> int:
    return max(20, font.size(key)[0] + 12)


def draw_keycap(
    surface: pygame.Surface,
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
    prims.rounded_rect(surface, rect.move(0, 2), (*theme.shade(color, 0.6), 255), 5)
    prims.rounded_rect(surface, rect, (*color, 255), 5, border=(*theme.KEYCAP_EDGE, 255))
    draw_text(surface, font, key, rect.center, text_color, center=True)
    return rect


def draw_key_hints(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    hints: list[tuple[str, str]],
    pos: tuple[float, float],
    color: theme.Color = theme.TEXT,
) -> int:
    """A row of ``[key] action`` hints. Returns the x after the last one."""
    x, y = pos
    for keys, action in hints:
        for k in keys.split("|"):
            rect = draw_keycap(surface, fonts.label, k, (x, y))
            x = rect.right + 4
        r = draw_text(surface, fonts.small, action, (x + 2, y + 10), color, anchor="midleft")
        x = r.right + 18
    return round(x)


def draw_pill(
    surface: pygame.Surface,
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
    rect = pygame.Rect(0, 0, w + 2 * pad[0], h + 2 * pad[1])
    rect.center = (round(center[0]), round(center[1]))
    prims.rounded_rect(surface, rect, (*fill, alpha), rect.height // 2)
    draw_text(surface, font, text, rect.center, text_color, center=True)
    return rect


def draw_meter(
    surface: pygame.Surface,
    rect: pygame.Rect,
    fraction: float,
    color: theme.Color,
    *,
    segments: int = 0,
    track: theme.Color = theme.BUTTON,
) -> None:
    """Rounded progress bar, optionally split into segments."""
    radius = rect.height // 2
    prims.rounded_rect(surface, rect, (*track, 255), radius)
    fraction = max(0.0, min(1.0, fraction))
    if fraction > 0:
        fill = rect.copy()
        fill.width = max(rect.height, round(rect.width * fraction))
        prims.rounded_rect(surface, fill, (*color, 255), radius)
        shine = pygame.Rect(fill.x + radius, fill.y + 2, max(0, fill.width - 2 * radius), 2)
        if shine.width > 0:
            prims.rounded_rect(surface, shine, (255, 255, 255, 70), 1)
    if segments > 1:
        for i in range(1, segments):
            x = rect.x + rect.width * i / segments
            pygame.draw.line(surface, theme.PANEL, (x, rect.y), (x, rect.bottom - 1), 2)


IconPainter = Callable[[pygame.Surface, pygame.Rect, bool], None]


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

    def draw(self, surface: pygame.Surface, fonts: theme.Fonts) -> None:
        hovered = self.rect.collidepoint(pygame.mouse.get_pos())
        radius = 8
        if self.primary:
            base = theme.BUTTON_HOVER if self.disabled else theme.ACCENT
            if hovered and not self.disabled:
                base = theme.shade(base, 1.12)
            prims.drop_shadow(surface, self.rect, radius, blur=10, offset=(0, 4), alpha=90)
            prims.rounded_rect(surface, self.rect, (*base, 255), radius)
            text_color = theme.TEXT_DIM if self.disabled else theme.PANEL
            draw_text(surface, fonts.large, self.label, self.rect.center, text_color, center=True)
            if self.hotkey_hint:
                draw_text(
                    surface,
                    fonts.label,
                    self.hotkey_hint.upper(),
                    (self.rect.right - 12, self.rect.centery),
                    theme.shade(text_color, 0.75) if not self.disabled else theme.TEXT_FAINT,
                    anchor="midright",
                )
            return

        if self.active:
            prims.rounded_rect(
                surface, self.rect, (*theme.ACCENT, 38), radius, border=(*theme.ACCENT, 200)
            )
        elif hovered:
            prims.rounded_rect(surface, self.rect, (*theme.BUTTON_HOVER, 255), radius)
        else:
            prims.rounded_rect(surface, self.rect, (*theme.BUTTON, 255), radius)
        if self.tile:
            self._draw_tile(surface, fonts)
            return
        x = self.rect.x + 10
        if self.icon is not None:
            box = pygame.Rect(0, 0, 24, 24)
            box.midleft = (x, self.rect.centery)
            self.icon(surface, box, self.active)
            x = box.right + 10
        text_color = theme.ACCENT if self.active else theme.TEXT
        if self.centered:
            draw_text(surface, fonts.large, self.label, self.rect.center, text_color, center=True)
            return
        font = fonts.bold if self.active else fonts.normal
        draw_text(surface, font, self.label, (x, self.rect.centery), text_color, anchor="midleft")
        if self.hotkey_hint:
            width = keycap_width(fonts.label, self.hotkey_hint)
            draw_keycap(
                surface,
                fonts.label,
                self.hotkey_hint,
                (self.rect.right - width - 8, self.rect.centery - 10),
                color=theme.ACCENT_DARK if self.active else theme.KEYCAP,
            )

    def _draw_tile(self, surface: pygame.Surface, fonts: theme.Fonts) -> None:
        r = self.rect
        if self.icon is not None:
            box = pygame.Rect(0, 0, 26, 26)
            box.center = (r.centerx, r.y + 20)
            self.icon(surface, box, self.active)
        text_color = theme.ACCENT if self.active else theme.TEXT_DIM
        draw_text(
            surface,
            fonts.label,
            self.label,
            (r.centerx, r.bottom - 7),
            text_color,
            anchor="midbottom",
        )
        if self.hotkey_hint:
            draw_text(
                surface,
                fonts.label,
                self.hotkey_hint,
                (r.right - 5, r.y + 3),
                theme.ACCENT if self.active else theme.TEXT_FAINT,
                anchor="topright",
            )


def modal_card(surface: pygame.Surface, rect: pygame.Rect) -> None:
    """Dim the screen and draw the card a modal sits on."""
    shade = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    shade.fill((6, 10, 20, 120))
    surface.blit(shade, (0, 0))
    draw_panel(surface, rect, 250, radius=14)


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

    def draw(self, surface: pygame.Surface, fonts: theme.Fonts) -> None:
        rect = pygame.Rect(0, 0, 440, 160)
        rect.center = surface.get_rect().center
        modal_card(surface, rect)
        draw_text(surface, fonts.large, self.title, (rect.x + 22, rect.y + 18))
        box = pygame.Rect(rect.x + 22, rect.y + 58, rect.width - 44, 40)
        prims.rounded_rect(
            surface, box, (*theme.BUTTON, 255), 8, border=(*theme.ACCENT, 255), border_width=2
        )
        text_rect = draw_text(
            surface, fonts.large, self.text, (box.x + 12, box.centery), anchor="midleft"
        )
        if pygame.time.get_ticks() // 500 % 2:
            pygame.draw.line(
                surface,
                theme.ACCENT,
                (text_rect.right + 2, box.y + 10),
                (text_rect.right + 2, box.bottom - 10),
                2,
            )
        draw_key_hints(
            surface,
            fonts,
            [("Enter", "save"), ("Esc", "cancel")],
            (rect.x + 22, rect.bottom - 40),
            theme.TEXT_DIM,
        )


class ListPicker:
    """Modal list. Click or Enter picks an item, Up/Down moves, Esc cancels."""

    ROW = 34
    MAX_ROWS = 12

    def __init__(self, title: str, items: list[str], on_done: Callable[[str | None], None]) -> None:
        self.title = title
        self.items = items
        self.on_done = on_done
        self.index = 0
        rows = min(self.MAX_ROWS, max(1, len(items)))
        self.rect = pygame.Rect(0, 0, 440, 112 + self.ROW * rows)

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
                self.index = (self.index + 1) % len(self.items)
            elif event.key == pygame.K_UP and self.items:
                self.index = (self.index - 1) % len(self.items)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, item in enumerate(self.items[: self.MAX_ROWS]):
                if self._row_rect(i).collidepoint(event.pos):
                    self.on_done(item)
                    return
            if not self.rect.collidepoint(event.pos):
                self.on_done(None)

    def draw(self, surface: pygame.Surface, fonts: theme.Fonts) -> None:
        self.rect.center = surface.get_rect().center
        modal_card(surface, self.rect)
        draw_text(surface, fonts.large, self.title, (self.rect.x + 22, self.rect.y + 18))
        if not self.items:
            draw_text(
                surface,
                fonts.normal,
                "Nothing saved yet",
                (self.rect.x + 22, self.rect.y + 64),
                theme.TEXT_DIM,
            )
        mouse = pygame.mouse.get_pos()
        for i, item in enumerate(self.items[: self.MAX_ROWS]):
            row = self._row_rect(i)
            selected = i == self.index
            if selected:
                prims.rounded_rect(
                    surface, row, (*theme.ACCENT, 40), 7, border=(*theme.ACCENT, 180)
                )
            elif row.collidepoint(mouse):
                prims.rounded_rect(surface, row, (*theme.BUTTON_HOVER, 255), 7)
            builtin = item.startswith("[")
            label = item.split("] ", 1)[1] if builtin and "] " in item else item
            draw_text(
                surface,
                fonts.bold if selected else fonts.normal,
                label,
                (row.x + 12, row.centery),
                theme.ACCENT if selected else theme.TEXT,
                anchor="midleft",
            )
            if builtin:
                tag = item[1:].split("]", 1)[0]
                draw_pill(
                    surface,
                    fonts.label,
                    tag.upper(),
                    (row.right - 44, row.centery),
                    theme.KEYCAP,
                    text_color=theme.TEXT_DIM,
                    pad=(8, 2),
                )
        draw_key_hints(
            surface,
            fonts,
            [("Up|Dn", "choose"), ("Enter", "load"), ("Esc", "cancel")],
            (self.rect.x + 22, self.rect.bottom - 40),
            theme.TEXT_DIM,
        )
