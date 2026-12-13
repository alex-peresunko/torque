"""Modal online leaderboard for one track: pick a run to race its ghost."""

from __future__ import annotations

from collections.abc import Callable

import pygame

from torque.game.render import prims
from torque.game.ui import theme
from torque.game.ui.widgets import draw_key_hints, draw_label, draw_text, modal_card
from torque.net.leaderboard import BoardEntry

_ROW = 32
_MAX_ROWS = 12
_WIDTH = 520


class LeaderboardView:
    """Shows the board for ``seed``; Enter or a click races the selected run.

    The scene feeds it results with :meth:`show` / :meth:`fail` as replies arrive."""

    def __init__(
        self,
        seed: int,
        me: str,
        *,
        on_pick: Callable[[BoardEntry], None],
        on_close: Callable[[], None],
        on_refresh: Callable[[], None],
        on_rename: Callable[[], None],
    ) -> None:
        self.seed = seed
        self.me = me.lower()
        self.on_pick = on_pick
        self.on_close = on_close
        self.on_refresh = on_refresh
        self.on_rename = on_rename
        self.entries: list[BoardEntry] | None = None
        self.message: str | None = "Loading..."
        self.index = 0
        self.rect = pygame.Rect(0, 0, _WIDTH, self._height())

    def show(self, entries: list[BoardEntry]) -> None:
        self.entries = entries[:_MAX_ROWS]
        self.message = None if entries else "No runs on this track yet: be the first!"
        mine = next((i for i, e in enumerate(self.entries) if e.nickname.lower() == self.me), 0)
        self.index = mine
        self.rect.height = self._height()

    def fail(self, error: str) -> None:
        self.message = error[:1].upper() + error[1:]

    def busy(self, text: str) -> None:
        self.message = text

    def _height(self) -> int:
        rows = len(self.entries) if self.entries else 1
        return 150 + _ROW * rows

    def _row_rect(self, i: int) -> pygame.Rect:
        return pygame.Rect(
            self.rect.x + 14, self.rect.y + 86 + i * _ROW, self.rect.width - 28, _ROW - 4
        )

    def handle_event(self, event: pygame.event.Event) -> None:
        entries = self.entries or []
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_ESCAPE, pygame.K_b):
                self.on_close()
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and entries:
                self.on_pick(entries[self.index])
            elif event.key == pygame.K_DOWN and entries:
                self.index = (self.index + 1) % len(entries)
            elif event.key == pygame.K_UP and entries:
                self.index = (self.index - 1) % len(entries)
            elif event.key in (pygame.K_r, pygame.K_F5):
                self.entries = None
                self.message = "Loading..."
                self.on_refresh()
            elif event.key == pygame.K_n:
                self.on_rename()
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i, entry in enumerate(entries):
                if self._row_rect(i).collidepoint(event.pos):
                    self.index = i
                    self.on_pick(entry)
                    return
            if not self.rect.collidepoint(event.pos):
                self.on_close()

    def draw(self, surface: pygame.Surface, fonts: theme.Fonts) -> None:
        self.rect.center = surface.get_rect().center
        r = self.rect
        modal_card(surface, r)
        draw_label(surface, fonts.label, "Online leaderboard", (r.x + 22, r.y + 16))
        draw_text(surface, fonts.large, f"Track {self.seed}", (r.x + 22, r.y + 32))
        who = f"You: {self.me}" if self.me else "No nickname yet"
        draw_text(
            surface, fonts.small, who, (r.right - 22, r.y + 40), theme.TEXT_DIM, anchor="topright"
        )
        header_y = r.y + 70
        for text, x, anchor in (
            ("#", r.x + 30, "topleft"),
            ("Player", r.x + 72, "topleft"),
            ("Distance", r.right - 120, "topright"),
            ("Time", r.right - 30, "topright"),
        ):
            draw_text(
                surface, fonts.label, text.upper(), (x, header_y), theme.TEXT_FAINT, anchor=anchor
            )

        mouse = pygame.mouse.get_pos()
        for i, entry in enumerate(self.entries or []):
            row = self._row_rect(i)
            selected = i == self.index
            mine = entry.nickname.lower() == self.me
            if selected:
                prims.rounded_rect(
                    surface, row, (*theme.ACCENT, 40), 7, border=(*theme.ACCENT, 180)
                )
            elif row.collidepoint(mouse):
                prims.rounded_rect(surface, row, (*theme.BUTTON_HOVER, 255), 7)
            color = theme.ACCENT if selected else theme.OK if mine else theme.TEXT
            y = row.centery
            medal = {1: theme.ACCENT, 2: theme.TEXT, 3: theme.WARN}.get(entry.rank)
            if medal is not None:
                prims.circle(surface, (row.x + 22, y), 10, medal)
                draw_text(
                    surface, fonts.label, str(entry.rank), (row.x + 22, y), theme.PANEL, center=True
                )
            else:
                draw_text(
                    surface,
                    fonts.normal,
                    str(entry.rank),
                    (row.x + 22, y),
                    theme.TEXT_DIM,
                    center=True,
                )
            font = fonts.bold if selected or mine else fonts.normal
            draw_text(surface, font, entry.nickname, (row.x + 58, y), color, anchor="midleft")
            draw_text(
                surface,
                fonts.bold,
                f"{entry.distance_m:.1f} m",
                (r.right - 120, y),
                color,
                anchor="midright",
            )
            draw_text(
                surface,
                fonts.normal,
                f"{entry.time_s:.0f} s",
                (r.right - 30, y),
                theme.TEXT_DIM,
                anchor="midright",
            )

        if self.message is not None:
            y = r.y + 86 + (_ROW * len(self.entries) if self.entries else 0) + 6
            draw_text(surface, fonts.normal, self.message, (r.x + 30, y), theme.TEXT_DIM)

        draw_key_hints(
            surface,
            fonts,
            [("Enter", "race ghost"), ("R", "refresh"), ("N", "nickname"), ("Esc", "close")],
            (r.x + 22, r.bottom - 40),
            theme.TEXT_DIM,
        )
