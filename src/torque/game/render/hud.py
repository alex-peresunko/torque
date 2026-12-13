"""Heads-up display and result overlay for the Run scene."""

from __future__ import annotations

from dataclasses import dataclass

import pygame

from torque.game.render import prims
from torque.game.render.draw import ground_palette
from torque.game.ui import theme
from torque.game.ui.widgets import (
    Button,
    draw_key_hints,
    draw_label,
    draw_meter,
    draw_panel,
    draw_pill,
    draw_text,
)
from torque.physics.session import EndReason, RunResult, RunSession, ThrottleMode
from torque.physics.terrain import Zone

RUN_HINTS = [
    ("M", "auto / manual"),
    ("A|D", "throttle"),
    ("R", "restart"),
    ("Esc", "build"),
    ("Wheel", "zoom"),
    ("F", "speed"),
    ("V", "sound"),
]
THRUST_HINT = ("Space", "thrust")
ACTUATE_HINT = ("W", "pistons / hinges")


def run_hints(*, thrusters: bool, actuators: bool) -> list[tuple[str, str]]:
    """Key hints for the run bar: the part controls only when the vehicle has those parts."""
    extra = [THRUST_HINT] if thrusters else []
    extra += [ACTUATE_HINT] if actuators else []
    return [*RUN_HINTS[:2], *extra, *RUN_HINTS[2:]]


_REASON_COLORS: dict[EndReason, theme.Color] = {
    EndReason.CORE_HIT_GROUND: theme.ERROR,
    EndReason.FELL_APART: theme.ERROR,
    EndReason.STUCK: theme.WARN,
    EndReason.OUT_OF_ENERGY: theme.WARN,
    EndReason.USER_ABORT: theme.TEXT_DIM,
}
_REASON_TITLES: dict[EndReason, str] = {
    EndReason.CORE_HIT_GROUND: "Crashed",
    EndReason.FELL_APART: "Fell apart",
    EndReason.STUCK: "Stuck",
    EndReason.OUT_OF_ENERGY: "Out of energy",
    EndReason.USER_ABORT: "Run stopped",
}

_MARGIN = 16
_REFUEL_FLASH_S = 1.2
"""How long the energy meter glows after a fuel box."""


@dataclass(frozen=True, slots=True)
class Rival:
    """The run being raced: who, how far they got, and how far their ghost is right now."""

    name: str
    target_m: float
    ghost_m: float | None = None


def draw_hud(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    session: RunSession,
    best_m: float | None,
    zone: Zone | None = None,
    *,
    rival: Rival | None = None,
    speed: int = 1,
) -> None:
    _draw_stats_card(surface, fonts, session, best_m, zone)
    _draw_badges(surface, fonts, session, speed)
    if rival is not None:
        _draw_progress(surface, fonts, session.distance, rival.target_m, rival.name)
        if rival.ghost_m is not None and session.result is None:
            _draw_gap(surface, fonts, session.distance - rival.ghost_m, rival.name)
    elif best_m is not None and best_m > 0:
        _draw_progress(surface, fonts, session.distance, best_m)
    if session.result is None:
        _draw_hint_bar(surface, fonts, session)


def _draw_stats_card(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    session: RunSession,
    best_m: float | None,
    zone: Zone | None,
) -> None:
    rect = pygame.Rect(_MARGIN, _MARGIN, 272, 176)
    draw_panel(surface, rect, 215)
    x, y = rect.x + 18, rect.y + 14
    draw_label(surface, fonts.label, "Distance", (x, y))
    if zone is not None:
        name = zone.display_name.upper()
        tag = f"{name}  LV {zone.level}" if zone.level else name
        palette = ground_palette(zone.kind)
        draw_text(
            surface, fonts.label, tag, (rect.right - 18, y), palette.cap_light, anchor="topright"
        )
    value = draw_text(surface, fonts.huge, f"{session.distance:.1f}", (x - 2, y + 12), theme.ACCENT)
    draw_text(
        surface,
        fonts.large,
        "m",
        (value.right + 6, value.bottom - 8),
        theme.TEXT_DIM,
        anchor="bottomleft",
    )

    y = value.bottom + 6
    best = f"{best_m:.1f} m" if best_m is not None else "-"
    columns = [
        ("Speed", f"{session.speed * 3.6:.0f} km/h"),
        ("Time", f"{session.time:.1f} s"),
        ("Best", best),
    ]
    col_w = (rect.width - 36) / len(columns)
    for i, (label, text) in enumerate(columns):
        cx = x + i * col_w
        draw_label(surface, fonts.label, label, (cx, y))
        draw_text(surface, fonts.bold, text, (cx, y + 15))

    y += 46
    frac = session.vehicle.energy_fraction
    color = theme.energy_color(frac)
    heading = draw_label(surface, fonts.label, "Energy", (x, y))
    refuelled = session.last_refuel_time
    if refuelled is not None and session.time - refuelled < _REFUEL_FLASH_S:
        color = theme.lerp_color(theme.TEXT, color, (session.time - refuelled) / _REFUEL_FLASH_S)
        draw_text(surface, fonts.label, "+ FUEL", (heading.right + 10, y), theme.OK)
    elif session.result is None:
        ahead = session.fuel.next_after(session.vehicle.position[0]).x - session.vehicle.position[0]
        draw_text(
            surface,
            fonts.label,
            f"fuel in {ahead:.0f} m",
            (heading.right + 10, y),
            theme.TEXT_FAINT,
        )
    draw_text(
        surface,
        fonts.label,
        f"{frac * 100:.0f}%",
        (rect.right - 18, y),
        color,
        anchor="topright",
    )
    draw_meter(
        surface,
        pygame.Rect(x, y + 17, rect.width - 36, 10),
        frac,
        color,
        segments=10,
    )


def _draw_badges(
    surface: pygame.Surface, fonts: theme.Fonts, session: RunSession, speed: int = 1
) -> None:
    right = surface.get_width() - _MARGIN
    y = _MARGIN + 14
    manual = session.throttle_mode is ThrottleMode.MANUAL
    vehicle = session.vehicle

    if manual:
        gauge = pygame.Rect(0, 0, 120, 26)
        gauge.topright = (right, y - 13)
        draw_panel(surface, gauge, 215, radius=13, shadow=False)
        mid = gauge.centerx
        track = pygame.Rect(gauge.x + 12, gauge.centery - 3, gauge.width - 24, 6)
        prims.rounded_rect(surface, track, (*theme.BUTTON, 255), 3)
        throttle = vehicle.throttle
        if abs(throttle) > 0.01:
            span = round(track.width / 2 * abs(throttle))
            fill = pygame.Rect(mid if throttle > 0 else mid - span, track.y, span, track.height)
            prims.rounded_rect(surface, fill, (*theme.ACCENT, 255), 3)
        pygame.draw.line(surface, theme.TEXT_DIM, (mid, track.y - 4), (mid, track.bottom + 3), 2)
        right = gauge.x - 8

    mode = _place_pill(surface, fonts, "MANUAL" if manual else "AUTO", right, y, manual=manual)
    right -= mode.width + 8

    if speed > 1:
        pill = _place_pill(surface, fonts, f"{speed}x SPEED", right, y, manual=True)
        right -= pill.width + 8

    seed = f"SEED {session.seed}"
    seed_rect = _place_pill(surface, fonts, seed, right, y)
    right -= seed_rect.width + 8

    if vehicle.has_actuators:
        text = "ACTUATED" if vehicle.actuators_on else "RETRACTED"
        pill = _place_pill(surface, fonts, text, right, y, manual=vehicle.actuators_on)
        right -= pill.width + 8

    if any(t.firing for t in vehicle.thrusters.values()):
        pill = _place_pill(surface, fonts, "THRUST", right, y, fill=theme.FLAME_OUTER)
        right -= pill.width + 8

    broken = vehicle.broken_count
    if broken:
        text = f"{broken} PART{'S' if broken > 1 else ''} BROKEN"
        _place_pill(surface, fonts, text, right, y, fill=theme.ERROR)


def _place_pill(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    text: str,
    right: float,
    y: float,
    *,
    manual: bool = False,
    fill: theme.Color | None = None,
) -> pygame.Rect:
    w, h = fonts.label.size(text)
    rect = pygame.Rect(0, 0, w + 24, h + 12)
    rect.midright = (round(right), round(y))
    if fill is None:
        fill = theme.ACCENT if manual else theme.PANEL
    text_color = theme.PANEL if fill == theme.ACCENT else theme.TEXT
    prims.drop_shadow(surface, rect, rect.height // 2, blur=8, offset=(0, 3), alpha=70)
    return draw_pill(
        surface, fonts.label, text, rect.center, fill, text_color=text_color, alpha=225, pad=(12, 6)
    )


def _draw_progress(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    distance: float,
    best_m: float,
    label: str = "Best",
) -> None:
    width = 320
    track = pygame.Rect(0, 0, width, 8)
    track.midtop = (surface.get_width() // 2, _MARGIN + 22)
    scale = max(best_m * 1.15, distance * 1.05, 1.0)
    prims.rounded_rect(surface, track.inflate(4, 4), (*theme.PANEL, 170), 6)
    beaten = distance > best_m
    draw_meter(
        surface, track, distance / scale, theme.OK if beaten else theme.ACCENT, track=theme.BUTTON
    )
    bx = track.x + track.width * best_m / scale
    pygame.draw.line(surface, theme.TEXT, (bx, track.y - 5), (bx, track.bottom + 4), 2)
    label_w = sum(fonts.label.size(ch)[0] + 1 for ch in label.upper())
    draw_label(surface, fonts.label, label, (bx - label_w / 2, track.y - 19), theme.TEXT)
    draw_text(
        surface,
        fonts.label,
        f"{best_m:.0f} m",
        (bx, track.bottom + 6),
        theme.TEXT,
        anchor="midtop",
    )


def _draw_gap(surface: pygame.Surface, fonts: theme.Fonts, gap_m: float, name: str) -> None:
    ahead = gap_m >= 0
    text = f"{abs(gap_m):.1f} m {'ahead of' if ahead else 'behind'} {name}"
    draw_pill(
        surface,
        fonts.label,
        text,
        (surface.get_width() // 2, _MARGIN + 66),
        theme.OK if ahead else theme.WARN,
        text_color=theme.PANEL,
        pad=(12, 5),
    )


def draw_toast(surface: pygame.Surface, fonts: theme.Fonts, text: str, color: theme.Color) -> None:
    """A short message near the bottom of the screen."""
    font = fonts.normal
    pill = pygame.Rect(0, 0, font.size(text)[0] + 40, 34)
    pill.midbottom = (surface.get_width() // 2, surface.get_height() - 24)
    draw_panel(surface, pill, 235, radius=17)
    prims.circle(surface, (pill.x + 18, pill.centery), 4, color)
    draw_text(surface, font, text, (pill.x + 30, pill.centery), theme.TEXT, anchor="midleft")


def _draw_hint_bar(surface: pygame.Surface, fonts: theme.Fonts, session: RunSession) -> None:
    vehicle = session.vehicle
    hints = run_hints(thrusters=bool(vehicle.thrusters), actuators=vehicle.has_actuators)
    height = 34
    y = surface.get_height() - _MARGIN - height
    # dry run on a 1 px surface to measure the row
    end = draw_key_hints(pygame.Surface((1, 1), pygame.SRCALPHA), fonts, hints, (0, 0))
    rect = pygame.Rect(_MARGIN, y, end + 8, height)
    draw_panel(surface, rect, 190, radius=height // 2, shadow=False)
    draw_key_hints(surface, fonts, hints, (rect.x + 14, rect.y + 7))


# ---- results ---------------------------------------------------------------------------------


def draw_zone_banner(surface: pygame.Surface, fonts: theme.Fonts, zone: Zone, age_s: float) -> None:
    """Big zone title that fades in and out when a new zone starts."""
    duration = 2.6
    if age_s >= duration:
        return
    fade = min(1.0, age_s / 0.3, (duration - age_s) / 0.6)
    alpha = round(255 * max(0.0, fade))
    palette = ground_palette(zone.kind)
    title = fonts.huge.render(zone.display_name, True, theme.TEXT)
    sub_text = "Take a breather" if zone.level == 0 else f"Zone level {zone.level}"
    sub = fonts.bold.render(sub_text, True, palette.cap_light)
    width = max(title.get_width(), sub.get_width()) + 80
    card = pygame.Rect(0, 0, width, title.get_height() + sub.get_height() + 34)
    card.center = (surface.get_width() // 2, round(surface.get_height() * 0.3))
    layer = pygame.Surface(card.size, pygame.SRCALPHA)
    local = layer.get_rect()
    prims.rounded_rect(layer, local, (*theme.PANEL, 200), 14)
    bar = pygame.Rect(0, 0, 56, 5)
    bar.midtop = (local.centerx, 10)
    prims.rounded_rect(layer, bar, (*palette.cap, 255), 2)
    layer.blit(title, title.get_rect(midtop=(local.centerx, 16)))
    layer.blit(sub, sub.get_rect(midtop=(local.centerx, 16 + title.get_height())))
    layer.set_alpha(alpha)
    surface.blit(layer, card.topleft)


def results_card(surface_size: tuple[int, int]) -> pygame.Rect:
    rect = pygame.Rect(0, 0, 460, 346)
    rect.center = (surface_size[0] // 2, surface_size[1] // 2)
    return rect


def results_buttons(card: pygame.Rect) -> tuple[pygame.Rect, pygame.Rect, pygame.Rect]:
    """Retry, Share and Build, side by side along the bottom of the card."""
    w = (card.width - 24 * 2 - 12 * 2) // 3
    retry = pygame.Rect(card.x + 24, card.bottom - 24 - 46, w, 46)
    share = pygame.Rect(retry.right + 12, retry.y, w, 46)
    build = pygame.Rect(share.right + 12, retry.y, w, 46)
    return retry, share, build


def frozen_backdrop(surface: pygame.Surface) -> pygame.Surface:
    """Blurred, darkened copy of the current frame, shown behind the results card."""
    image = prims.blurred_copy(surface, 5)
    shade = pygame.Surface(image.get_size(), pygame.SRCALPHA)
    shade.fill((8, 12, 24, 110))
    image.blit(shade, (0, 0))
    return image


def draw_results(
    surface: pygame.Surface,
    fonts: theme.Fonts,
    result: RunResult,
    *,
    new_best: bool,
    best_m: float | None,
    buttons: list[Button],
    rival: Rival | None = None,
) -> None:
    card = results_card(surface.get_size())
    draw_panel(surface, card, 245, radius=16)
    color = _REASON_COLORS.get(result.reason, theme.TEXT_DIM)
    cx = card.centerx

    # short accent bar in the reason's colour
    strip = pygame.Rect(0, 0, 56, 5)
    strip.midtop = (card.centerx, card.y + 14)
    prims.rounded_rect(surface, strip, (*color, 255), 2)

    title = _REASON_TITLES.get(result.reason, "Run over")
    draw_text(surface, fonts.title, title, (cx, card.y + 40), color, center=True)
    draw_text(
        surface,
        fonts.normal,
        result.reason.description,
        (cx, card.y + 70),
        theme.TEXT_DIM,
        center=True,
    )

    value = fonts.huge.render(f"{result.distance_m:.1f}", True, theme.ACCENT)
    unit = fonts.large.render(" m", True, theme.TEXT_DIM)
    total = value.get_width() + unit.get_width()
    vx = cx - total // 2
    vy = card.y + 96
    surface.blit(value, (vx, vy))
    surface.blit(unit, (vx + value.get_width(), vy + value.get_height() - unit.get_height() - 8))
    draw_text(
        surface,
        fonts.normal,
        f"in {result.time_s:.1f} s",
        (cx, vy + value.get_height() + 10),
        theme.TEXT_DIM,
        center=True,
    )

    badge_y = vy + value.get_height() + 44
    if new_best:
        draw_pill(
            surface,
            fonts.bold,
            "NEW BEST",
            (cx, badge_y),
            theme.OK,
            text_color=theme.PANEL,
            pad=(16, 5),
        )
    elif best_m is not None:
        draw_text(
            surface, fonts.bold, f"Best  {best_m:.1f} m", (cx, badge_y), theme.TEXT, center=True
        )
    if rival is not None:
        gap = result.distance_m - rival.target_m
        if gap > 0:
            text, color = f"You beat {rival.name} by {gap:.1f} m!", theme.OK
        else:
            text, color = f"{rival.name} is {-gap:.1f} m ahead", theme.WARN
        draw_text(surface, fonts.bold, text, (cx, badge_y + 30), color, center=True)

    for button in buttons:
        button.draw(surface, fonts)
