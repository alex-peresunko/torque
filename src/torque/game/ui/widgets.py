"""Minimal immediate-mode-ish widgets: buttons, a text prompt and a list picker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pygame

from torque.game.ui import theme


def draw_panel(surface: pygame.Surface, rect: pygame.Rect, alpha: int = 235) -> None:
    panel = pygame.Surface(rect.size, pygame.SRCALPHA)
    panel.fill((*theme.PANEL, alpha))
    surface.blit(panel, rect.topleft)
    pygame.draw.rect(surface, theme.PANEL_EDGE, rect, 1, border_radius=4)


def draw_text(
    surface: pygame.Surface,
    font: pygame.font.Font,
    text: str,
    pos: tuple[float, float],
    color: theme.Color = theme.TEXT,
    *,
    center: bool = False,
) -> pygame.Rect:
    image = font.render(text, True, color)
    rect = image.get_rect()
    if center:
        rect.center = (round(pos[0]), round(pos[1]))
    else:
        rect.topleft = (round(pos[0]), round(pos[1]))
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


@dataclass(eq=False)
class Button:
    rect: pygame.Rect
    label: str
    on_click: Callable[[], None]
    hotkey_hint: str = ""
    active: bool = False
    tooltip: str = ""

    def handle_event(self, event: pygame.event.Event) -> bool:
        if (
            event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1
            and self.rect.collidepoint(event.pos)
        ):
            self.on_click()
            return True
        return False

    def draw(self, surface: pygame.Surface, font: pygame.font.Font) -> None:
        hovered = self.rect.collidepoint(pygame.mouse.get_pos())
        color = (
            theme.BUTTON_ACTIVE
            if self.active
            else (theme.BUTTON_HOVER if hovered else theme.BUTTON)
        )
        pygame.draw.rect(surface, color, self.rect, border_radius=4)
        text_color = theme.PANEL if self.active else theme.TEXT
        draw_text(surface, font, self.label, (self.rect.x + 10, self.rect.centery - 8), text_color)
        if self.hotkey_hint:
            hint = font.render(
                self.hotkey_hint, True, theme.PANEL if self.active else theme.TEXT_DIM
            )
            surface.blit(hint, (self.rect.right - hint.get_width() - 8, self.rect.centery - 8))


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
        rect = pygame.Rect(0, 0, 460, 130)
        rect.center = surface.get_rect().center
        draw_panel(surface, rect, 250)
        draw_text(surface, fonts.normal, self.title, (rect.x + 16, rect.y + 14), theme.TEXT_DIM)
        box = pygame.Rect(rect.x + 16, rect.y + 48, rect.width - 32, 36)
        pygame.draw.rect(surface, theme.BUTTON, box, border_radius=4)
        caret = "_" if pygame.time.get_ticks() // 500 % 2 else " "
        draw_text(surface, fonts.large, self.text + caret, (box.x + 8, box.y + 6))
        draw_text(
            surface,
            fonts.small,
            "Enter: OK    Esc: cancel",
            (rect.x + 16, rect.bottom - 26),
            theme.TEXT_DIM,
        )


class ListPicker:
    """Modal list. Click or Enter picks an item, Up/Down moves, Esc cancels."""

    ROW = 30

    def __init__(self, title: str, items: list[str], on_done: Callable[[str | None], None]) -> None:
        self.title = title
        self.items = items
        self.on_done = on_done
        self.index = 0
        self.rect = pygame.Rect(0, 0, 420, 90 + self.ROW * min(12, max(1, len(items))))

    def _row_rect(self, i: int) -> pygame.Rect:
        return pygame.Rect(
            self.rect.x + 12, self.rect.y + 48 + i * self.ROW, self.rect.width - 24, self.ROW - 4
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
            for i, item in enumerate(self.items[:12]):
                if self._row_rect(i).collidepoint(event.pos):
                    self.on_done(item)
                    return
            if not self.rect.collidepoint(event.pos):
                self.on_done(None)

    def draw(self, surface: pygame.Surface, fonts: theme.Fonts) -> None:
        self.rect.center = surface.get_rect().center
        draw_panel(surface, self.rect, 250)
        draw_text(
            surface, fonts.normal, self.title, (self.rect.x + 16, self.rect.y + 14), theme.TEXT_DIM
        )
        if not self.items:
            draw_text(
                surface,
                fonts.normal,
                "(nothing saved yet)",
                (self.rect.x + 16, self.rect.y + 52),
                theme.TEXT_DIM,
            )
        mouse = pygame.mouse.get_pos()
        for i, item in enumerate(self.items[:12]):
            row = self._row_rect(i)
            if i == self.index or row.collidepoint(mouse):
                pygame.draw.rect(surface, theme.BUTTON_HOVER, row, border_radius=4)
            draw_text(surface, fonts.normal, item, (row.x + 8, row.y + 4))
