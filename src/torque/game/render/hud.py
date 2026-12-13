"""Heads-up display and result overlay for the Run scene."""

from __future__ import annotations

import pygame

from torque.game.ui import theme
from torque.game.ui.widgets import draw_panel, draw_text
from torque.physics.session import RunResult, RunSession, ThrottleMode

RUN_HELP = (
    "M: auto/manual   A/D or ←/→: throttle (manual)   "
    "R: restart   Esc/B: back to build   Wheel: zoom"
)


def draw_hud(
    surface: pygame.Surface, fonts: theme.Fonts, session: RunSession, best_m: float | None
) -> None:
    rect = pygame.Rect(12, 12, 290, 178)
    draw_panel(surface, rect, 200)
    x, y = rect.x + 14, rect.y + 10
    draw_text(surface, fonts.large, f"{session.distance:7.1f} m", (x, y), theme.ACCENT)
    y += 36
    best = f"{best_m:.1f} m" if best_m is not None else "—"
    rows = [
        ("Best", best),
        ("Speed", f"{session.speed * 3.6:5.1f} km/h"),
        ("Time", f"{session.time:5.1f} s"),
        ("Seed", str(session.seed)),
    ]
    for label, value in rows:
        draw_text(surface, fonts.normal, label, (x, y), theme.TEXT_DIM)
        draw_text(surface, fonts.normal, value, (x + 90, y))
        y += 22

    # energy bar
    vehicle = session.vehicle
    bar = pygame.Rect(x, y + 4, rect.width - 28, 12)
    pygame.draw.rect(surface, theme.BUTTON, bar, border_radius=3)
    frac = vehicle.energy_fraction
    fill = bar.copy()
    fill.width = round(bar.width * frac)
    color = theme.OK if frac > 0.3 else (theme.WARN if frac > 0.1 else theme.ERROR)
    pygame.draw.rect(surface, color, fill, border_radius=3)
    draw_text(
        surface, fonts.small, f"energy {frac * 100:3.0f}%", (bar.x, bar.bottom + 2), theme.TEXT_DIM
    )

    mode = session.throttle_mode
    mode_text = "AUTO" if mode is ThrottleMode.AUTO else f"MANUAL {vehicle.throttle:+.0%}"
    mode_rect = pygame.Rect(rect.right + 10, rect.y, 170, 30)
    draw_panel(surface, mode_rect, 200)
    draw_text(
        surface,
        fonts.normal,
        mode_text,
        mode_rect.center,
        theme.ACCENT if mode is ThrottleMode.MANUAL else theme.TEXT,
        center=True,
    )

    broken = len(vehicle.broken_links)
    if broken:
        draw_text(
            surface,
            fonts.normal,
            f"{broken} part(s) broken",
            (mode_rect.x + 6, mode_rect.bottom + 8),
            theme.ERROR,
        )

    draw_text(surface, fonts.small, RUN_HELP, (14, surface.get_height() - 24), theme.PANEL)


def draw_results(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    result: RunResult,
    *,
    new_best: bool,
    best_m: float | None,
) -> None:
    shade = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    shade.fill((0, 0, 0, 90))
    surface.blit(shade, (0, 0))
    rect = pygame.Rect(0, 0, 460, 250)
    rect.center = surface.get_rect().center
    draw_panel(surface, rect, 245)
    cx = rect.centerx
    draw_text(
        surface,
        fonts.normal,
        result.reason.description,
        (cx, rect.y + 30),
        theme.TEXT_DIM,
        center=True,
    )
    draw_text(
        surface,
        fonts.huge,
        f"{result.distance_m:.1f} m",
        (cx, rect.y + 85),
        theme.ACCENT,
        center=True,
    )
    draw_text(
        surface,
        fonts.normal,
        f"in {result.time_s:.1f} s",
        (cx, rect.y + 125),
        theme.TEXT_DIM,
        center=True,
    )
    if new_best:
        draw_text(surface, fonts.large, "NEW BEST!", (cx, rect.y + 162), theme.OK, center=True)
    elif best_m is not None:
        draw_text(
            surface,
            fonts.normal,
            f"Best: {best_m:.1f} m",
            (cx, rect.y + 162),
            theme.TEXT,
            center=True,
        )
    draw_text(
        surface,
        fonts.normal,
        "R / Space: retry     B / Esc: back to build",
        (cx, rect.bottom - 30),
        theme.TEXT,
        center=True,
    )
