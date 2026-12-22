"""Heads-up display and result overlay for the Run scene."""

from __future__ import annotations

import math
from dataclasses import dataclass

import pygame

from torque.game.keymap import Action, Keymap
from torque.game.render import prims
from torque.game.render.canvas import Canvas, Frozen
from torque.game.render.ground import ground_palette
from torque.game.ui import theme
from torque.game.ui.widgets import (
    Button,
    draw_key_hints,
    draw_label,
    draw_meter,
    draw_panel,
    draw_pill,
    draw_spaced,
    draw_text,
    key_hints_width,
    spaced_width,
)
from torque.physics.session import EndReason, RunResult, RunSession, ThrottleMode
from torque.physics.terrain import Zone
from torque.physics.tricks import Trick, TrickKind, TrickStats
from torque.physics.vehicle import Vehicle
from torque.physics.wind import WindLevel

_WIND_PILL_MS = 3.0
"""Show the wind badge once the wind at the driver is at least this strong (m/s)."""
_WIND_STRONG_MS = 8.0
"""The badge turns to a warning from this wind speed (m/s)."""
_THIN_AIR_SHARE = 0.9
"""Show the thin-air badge once wings have less than this share of their lift."""


def run_hints(keymap: Keymap, *, thrusters: bool, actuators: bool) -> list[tuple[str, str]]:
    """Key hints for the run bar: the part controls only when the vehicle has those parts."""
    key = keymap.label
    hints = [
        (key(Action.THROTTLE_MODE), "auto / manual"),
        (f"{key(Action.BACKWARD)}|{key(Action.FORWARD)}", "throttle"),
    ]
    if thrusters:
        hints.append((key(Action.ROCKET), "light rocket"))
    if actuators:
        hints.append((key(Action.ACTUATE), "pistons / hinges"))
    return [
        *hints,
        (key(Action.RESTART), "restart"),
        ("Esc", "build"),
        ("Wheel", "zoom"),
        (key(Action.SPEED), "speed"),
        (key(Action.SOUND), "sound"),
        ("F2", "settings"),
    ]


_REASON_COLORS: dict[EndReason, theme.Color] = {
    EndReason.CORE_HIT_GROUND: theme.ERROR,
    EndReason.CORE_HIT_ROOF: theme.ERROR,
    EndReason.CORE_HIT_OBSTACLE: theme.ERROR,
    EndReason.FELL_APART: theme.ERROR,
    EndReason.STUCK: theme.WARN,
    EndReason.OUT_OF_ENERGY: theme.WARN,
    EndReason.DROWNED: theme.ERROR,
    EndReason.USER_ABORT: theme.TEXT_DIM,
}
_REASON_TITLES: dict[EndReason, str] = {
    EndReason.CORE_HIT_GROUND: "Crashed",
    EndReason.CORE_HIT_ROOF: "Crashed",
    EndReason.CORE_HIT_OBSTACLE: "Crashed",
    EndReason.FELL_APART: "Fell apart",
    EndReason.STUCK: "Stuck",
    EndReason.OUT_OF_ENERGY: "Out of energy",
    EndReason.DROWNED: "Sunk",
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
    canvas: Canvas,
    fonts: theme.Fonts,
    session: RunSession,
    best_m: float | None,
    zone: Zone | None = None,
    *,
    keymap: Keymap,
    rival: Rival | None = None,
    speed: int = 1,
) -> None:
    _draw_stats_card(canvas, fonts, session, best_m, zone)
    _draw_badges(canvas, fonts, session, speed)
    if rival is not None:
        _draw_progress(canvas, fonts, session.distance, rival.target_m, rival.name)
        if rival.ghost_m is not None and session.result is None:
            _draw_gap(canvas, fonts, session.distance - rival.ghost_m, rival.name)
    elif best_m is not None and best_m > 0:
        _draw_progress(canvas, fonts, session.distance, best_m)
    if session.result is None:
        _draw_hint_bar(canvas, fonts, session, keymap)


def _draw_stats_card(
    canvas: Canvas,
    fonts: theme.Fonts,
    session: RunSession,
    best_m: float | None,
    zone: Zone | None,
) -> None:
    rect = pygame.Rect(_MARGIN, _MARGIN, 272, 176)
    draw_panel(canvas, rect, 215)
    x, y = rect.x + 18, rect.y + 14
    draw_label(canvas, fonts.label, "Distance", (x, y))
    if zone is not None:
        name = zone.display_name.upper()
        tag = f"{name}  LV {zone.level}" if zone.level else name
        palette = ground_palette(zone.kind)
        draw_text(
            canvas, fonts.label, tag, (rect.right - 18, y), palette.cap_light, anchor="topright"
        )
    value = draw_text(canvas, fonts.huge, f"{session.distance:.1f}", (x - 2, y + 12), theme.ACCENT)
    draw_text(
        canvas,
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
        draw_label(canvas, fonts.label, label, (cx, y))
        draw_text(canvas, fonts.bold, text, (cx, y + 15))

    y += 46
    frac = session.vehicle.energy_fraction
    color = theme.energy_color(frac)
    heading = draw_label(canvas, fonts.label, "Energy", (x, y))
    refuelled = session.last_refuel_time
    if refuelled is not None and session.time - refuelled < _REFUEL_FLASH_S:
        color = theme.lerp_color(theme.TEXT, color, (session.time - refuelled) / _REFUEL_FLASH_S)
        draw_text(canvas, fonts.label, "+ FUEL", (heading.right + 10, y), theme.OK)
    elif session.result is None:
        ahead = session.fuel.next_after(session.vehicle.position[0]).x - session.vehicle.position[0]
        draw_text(
            canvas,
            fonts.label,
            f"fuel in {ahead:.0f} m",
            (heading.right + 10, y),
            theme.TEXT_FAINT,
        )
    draw_text(
        canvas,
        fonts.label,
        f"{frac * 100:.0f}%",
        (rect.right - 18, y),
        color,
        anchor="topright",
    )
    draw_meter(
        canvas,
        pygame.Rect(x, y + 17, rect.width - 36, 10),
        frac,
        color,
        segments=10,
    )


def _draw_badges(canvas: Canvas, fonts: theme.Fonts, session: RunSession, speed: int = 1) -> None:
    right = canvas.get_width() - _MARGIN
    y = _MARGIN + 14
    manual = session.throttle_mode is ThrottleMode.MANUAL
    vehicle = session.vehicle

    if manual:
        gauge = pygame.Rect(0, 0, 120, 26)
        gauge.topright = (right, y - 13)
        draw_panel(canvas, gauge, 215, radius=13, shadow=False)
        mid = gauge.centerx
        track = pygame.Rect(gauge.x + 12, gauge.centery - 3, gauge.width - 24, 6)
        canvas.rounded_rect(track, (*theme.BUTTON, 255), 3)
        throttle = vehicle.throttle
        if abs(throttle) > 0.01:
            span = round(track.width / 2 * abs(throttle))
            fill = pygame.Rect(mid if throttle > 0 else mid - span, track.y, span, track.height)
            canvas.rounded_rect(fill, (*theme.ACCENT, 255), 3)
        canvas.hairline((mid, track.y - 4), (mid, track.bottom + 3), theme.TEXT_DIM, 2)
        right = gauge.x - 8

    mode = _place_pill(canvas, fonts, "MANUAL" if manual else "AUTO", right, y, manual=manual)
    right -= mode.width + 8

    if speed > 1:
        pill = _place_pill(canvas, fonts, f"{speed}x SPEED", right, y, manual=True)
        right -= pill.width + 8

    seed = f"SEED {session.seed}"
    seed_rect = _place_pill(canvas, fonts, seed, right, y)
    right -= seed_rect.width + 8

    if vehicle.has_actuators:
        text = "ACTUATED" if vehicle.actuators_on else "RETRACTED"
        pill = _place_pill(canvas, fonts, text, right, y, manual=vehicle.actuators_on)
        right -= pill.width + 8

    for text, tint in _status_pills(session):
        right -= _place_pill(canvas, fonts, text, right, y, fill=tint).width + 8


Pill = tuple[str, theme.Color | None]


def _status_pills(session: RunSession) -> list[Pill]:
    """Badges for what the vehicle is going through, right to left: rocket, wings, water,
    wind and damage."""
    vehicle = session.vehicle
    live = session.result is None
    pills: list[Pill] = []
    rocket = _rocket_pill(vehicle)
    if rocket is not None:
        pills.append(rocket)
    if vehicle.wing_shake > 0.0 and live:
        pills.append(("WING FLUTTER", theme.ERROR))
    lift = vehicle.lift_share
    if vehicle.has_wings and lift < _THIN_AIR_SHARE and live:
        pills.append(
            (f"THIN AIR {lift * 100:.0f}% LIFT", theme.ERROR if lift < 0.3 else theme.WARN)
        )
    if session.under_s > 0.0 and live:
        left = session.breath * vehicle.water.breath_s
        pills.append((f"AIR {left:.1f} s", theme.ERROR if session.breath < 0.5 else theme.WARN))
    wind = _wind_speed(vehicle)
    if wind >= _WIND_PILL_MS:
        pills.append((f"WIND {wind:.0f} m/s", theme.WARN if wind >= _WIND_STRONG_MS else None))
    broken = vehicle.broken_count
    if broken:
        pills.append((f"{broken} PART{'S' if broken > 1 else ''} BROKEN", theme.ERROR))
    return pills


def _rocket_pill(vehicle: Vehicle) -> Pill | None:
    """The rocket badge: how many are left, and how much of a burning one."""
    if not vehicle.thrusters:
        return None
    left = len(vehicle.rockets_ready())
    total = len(vehicle.thrusters)
    burning = vehicle.rockets_burning
    if burning:
        fuel = max(t.burn_left for t in burning)
        return f"BURNING {fuel:.1f} s  ·  ROCKETS {left}/{total}", theme.FLAME_OUTER
    return f"ROCKETS {left}/{total}", (theme.ERROR if left == 0 else None)


def _wind_speed(vehicle: Vehicle) -> float:
    """Wind speed (m/s) where the driver is."""
    wx, wy = vehicle.air.at(vehicle.core.body.position.y)
    return math.hypot(wx, wy)


def _place_pill(
    canvas: Canvas,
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
    text_color = theme.PANEL if fill in (theme.ACCENT, theme.WARN) else theme.TEXT
    canvas.drop_shadow(rect, rect.height // 2, blur=8, offset=(0, 3), alpha=70)
    return draw_pill(
        canvas, fonts.label, text, rect.center, fill, text_color=text_color, alpha=225, pad=(12, 6)
    )


def _draw_progress(
    canvas: Canvas,
    fonts: theme.Fonts,
    distance: float,
    best_m: float,
    label: str = "Best",
) -> None:
    width = 320
    track = pygame.Rect(0, 0, width, 8)
    track.midtop = (canvas.get_width() // 2, _MARGIN + 22)
    scale = max(best_m * 1.15, distance * 1.05, 1.0)
    canvas.rounded_rect(track.inflate(4, 4), (*theme.PANEL, 170), 6)
    beaten = distance > best_m
    draw_meter(
        canvas, track, distance / scale, theme.OK if beaten else theme.ACCENT, track=theme.BUTTON
    )
    bx = track.x + track.width * best_m / scale
    canvas.hairline((bx, track.y - 5), (bx, track.bottom + 4), theme.TEXT, 2)
    label_w = sum(fonts.label.size(ch)[0] + 1 for ch in label.upper())
    draw_label(canvas, fonts.label, label, (bx - label_w / 2, track.y - 19), theme.TEXT)
    draw_text(
        canvas,
        fonts.label,
        f"{best_m:.0f} m",
        (bx, track.bottom + 6),
        theme.TEXT,
        anchor="midtop",
    )


def _draw_gap(canvas: Canvas, fonts: theme.Fonts, gap_m: float, name: str) -> None:
    ahead = gap_m >= 0
    text = f"{abs(gap_m):.1f} m {'ahead of' if ahead else 'behind'} {name}"
    draw_pill(
        canvas,
        fonts.label,
        text,
        (canvas.get_width() // 2, _MARGIN + 66),
        theme.OK if ahead else theme.WARN,
        text_color=theme.PANEL,
        pad=(12, 5),
    )


# ---- tricks ----------------------------------------------------------------------------------

TRICK_POPUP_S = 1.8
"""How long a trick's callout stays up."""


@dataclass(frozen=True, slots=True)
class TrickPopup:
    title: str
    detail: str


def trick_popup(tricks: list[Trick]) -> TrickPopup:
    """One callout for the tricks finished together, e.g. a flip and the air it took."""
    titles: list[str] = []
    details: list[str] = []
    for trick in tricks:
        match trick.kind:
            case TrickKind.AIR:
                titles.append("HUGE AIR" if trick.amount >= 2.0 else "BIG AIR")
                details.append(f"{trick.amount:.1f} s air")
            case TrickKind.BACKFLIP | TrickKind.FRONTFLIP:
                name = "BACKFLIP" if trick.kind is TrickKind.BACKFLIP else "FRONTFLIP"
                n = round(trick.amount)
                titles.insert(0, {1: name, 2: f"DOUBLE {name}", 3: f"TRIPLE {name}"}.get(n, name))
                if n > 3:
                    details.insert(0, f"x{n}")
            case TrickKind.WHEELIE:
                titles.append("WHEELIE")
                details.append(f"{trick.amount:.0f} m")
    # a flip already says it flew: keep the air as the detail only
    if len(titles) > 1 and titles[0].endswith("FLIP"):
        titles = [t for t in titles if not t.endswith("AIR")]
    return TrickPopup(" + ".join(titles), "  ·  ".join(details))


def draw_trick_popup(canvas: Canvas, fonts: theme.Fonts, popup: TrickPopup, age_s: float) -> None:
    """A callout that pops in above the vehicle's lane, drifts up and fades."""
    if age_s >= TRICK_POPUP_S:
        return
    t = age_s / TRICK_POPUP_S
    fade = min(1.0, age_s / 0.08, (TRICK_POPUP_S - age_s) / 0.5)
    alpha = round(255 * max(0.0, fade))
    rise = 26 * t
    title_w, title_h = fonts.huge.size(popup.title)
    detail_w, detail_h = fonts.large.size(popup.detail) if popup.detail else (0, 0)
    box = pygame.Rect(0, 0, max(title_w, detail_w) + 16, title_h + detail_h + 12)
    box.midtop = (canvas.get_width() // 2, round(canvas.get_height() * 0.17 - rise))
    with canvas.group(alpha, box) as layer:
        cx = box.width // 2
        for dx, dy in ((2, 3), (0, 0)):
            color = theme.PANEL if dy else theme.ACCENT
            layer.text(fonts.huge, popup.title, (cx + dx, dy), color, anchor="midtop")
        if popup.detail:
            for dx, dy in ((1, 2), (0, 0)):
                color = theme.PANEL if dy else theme.TEXT
                layer.text(
                    fonts.large, popup.detail, (cx + dx, title_h + dy), color, anchor="midtop"
                )


def trick_summary(stats: TrickStats) -> str | None:
    """One line for the results card: the run's best stunts."""
    parts: list[str] = []
    if stats.best_air_s:
        parts.append(f"{stats.best_air_s:.1f} s air")
    if stats.flips:
        parts.append(f"{stats.flips} flip" + ("s" if stats.flips > 1 else ""))
    if stats.best_wheelie_m:
        parts.append(f"{stats.best_wheelie_m:.0f} m wheelie")
    return "Tricks:  " + "  ·  ".join(parts) if parts else None


def draw_toast(canvas: Canvas, fonts: theme.Fonts, text: str, color: theme.Color) -> None:
    """A short message near the bottom of the screen."""
    font = fonts.normal
    pill = pygame.Rect(0, 0, font.size(text)[0] + 40, 34)
    pill.midbottom = (canvas.get_width() // 2, canvas.get_height() - 24)
    draw_panel(canvas, pill, 235, radius=17)
    canvas.circle((pill.x + 18, pill.centery), 4, color)
    draw_text(canvas, font, text, (pill.x + 30, pill.centery), theme.TEXT, anchor="midleft")


def _draw_hint_bar(canvas: Canvas, fonts: theme.Fonts, session: RunSession, keymap: Keymap) -> None:
    vehicle = session.vehicle
    hints = run_hints(keymap, thrusters=bool(vehicle.thrusters), actuators=vehicle.has_actuators)
    height = 34
    y = canvas.get_height() - _MARGIN - height
    end = key_hints_width(fonts, hints)
    rect = pygame.Rect(_MARGIN, y, end + 8, height)
    draw_panel(canvas, rect, 190, radius=height // 2, shadow=False)
    draw_key_hints(canvas, fonts, hints, (rect.x + 14, rect.y + 7))


# ---- results ---------------------------------------------------------------------------------


def draw_zone_banner(
    canvas: Canvas,
    fonts: theme.Fonts,
    zone: Zone,
    age_s: float,
    wind: WindLevel = WindLevel.CALM,
) -> None:
    """Big zone title that fades in and out when a new zone starts."""
    duration = 3.4
    if age_s >= duration:
        return
    fade = max(0.0, min(1.0, age_s / 0.45, (duration - age_s) / 0.8))
    accent = ground_palette(zone.kind).cap_light
    sub = "Take a breather" if zone.level == 0 else f"Zone {zone.level}"
    if wind is not WindLevel.CALM:
        sub += f"  \u00b7  {wind.display_name}"
    title = zone.display_name.upper()
    # the letters settle into place, like the title of a film
    gap = 5.0 + 9.0 * (1.0 - min(1.0, age_s / 1.4)) ** 3
    title_w = spaced_width(fonts.poster, title, 14.0)
    title_h = fonts.poster.get_height()
    card = pygame.Rect(0, 0, round(max(title_w, 420)) + 80, title_h + 56)
    card.center = (canvas.get_width() // 2, round(canvas.get_height() * 0.27))
    mid = card.width / 2
    # a soft patch of dusk keeps the letters clear of bright clouds
    dusk = prims.radial_glow(96, (8, 12, 34), 210)
    canvas.image(
        dusk,
        (card.centerx, card.y + title_h * 0.62),
        anchor="center",
        size=(title_w * 1.5, title_h * 3.0),
        alpha=round(255 * fade),
    )
    for offset, tone, alpha in ((3, (10, 12, 26), 120), (0, theme.TEXT, 255)):
        with canvas.group(round(alpha * fade), card) as layer:
            draw_spaced(layer, fonts.poster, title, (mid, 4 + offset), color=tone, gap=gap)
            if not offset:
                continue
            draw_spaced(layer, fonts.bold, sub.upper(), (mid, title_h + 15), color=tone, gap=3.0)
    with canvas.group(round(255 * fade), card) as layer:
        sub_w = spaced_width(fonts.bold, sub.upper(), 3.0)
        draw_spaced(layer, fonts.bold, sub.upper(), (mid, title_h + 14), color=theme.TEXT, gap=3.0)
        y = title_h + 14 + fonts.bold.get_height() / 2
        reach = 70.0 * min(1.0, age_s / 0.9)
        for side in (-1, 1):
            x = mid + side * (sub_w / 2 + 16)
            layer.line((x, y), (x + side * reach, y), 2.0, accent)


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


def frozen_backdrop(canvas: Canvas) -> Frozen:
    """Blurred, darkened copy of the current frame, shown behind the results card."""
    return canvas.freeze(5, (8, 12, 24, 110))


def draw_results(
    canvas: Canvas,
    fonts: theme.Fonts,
    result: RunResult,
    *,
    new_best: bool,
    best_m: float | None,
    buttons: list[Button],
    rival: Rival | None = None,
    tricks: TrickStats | None = None,
) -> None:
    card = results_card(canvas.get_size())
    draw_panel(canvas, card, 245, radius=16)
    color = _REASON_COLORS.get(result.reason, theme.TEXT_DIM)
    cx = card.centerx

    # short accent bar in the reason's colour
    strip = pygame.Rect(0, 0, 56, 5)
    strip.midtop = (card.centerx, card.y + 14)
    canvas.rounded_rect(strip, (*color, 255), 2)

    title = _REASON_TITLES.get(result.reason, "Run over")
    draw_text(canvas, fonts.title, title, (cx, card.y + 40), color, center=True)
    draw_text(
        canvas,
        fonts.normal,
        result.reason.description,
        (cx, card.y + 70),
        theme.TEXT_DIM,
        center=True,
    )

    value_text = f"{result.distance_m:.1f}"
    value_w, value_h = fonts.huge.size(value_text)
    unit_w, unit_h = fonts.large.size(" m")
    vx = cx - (value_w + unit_w) // 2
    vy = card.y + 96
    canvas.text(fonts.huge, value_text, (vx, vy), theme.ACCENT)
    canvas.text(fonts.large, " m", (vx + value_w, vy + value_h - unit_h - 8), theme.TEXT_DIM)
    draw_text(
        canvas,
        fonts.normal,
        f"in {result.time_s:.1f} s",
        (cx, vy + value_h + 10),
        theme.TEXT_DIM,
        center=True,
    )

    badge_y = vy + value_h + 44
    if new_best:
        draw_pill(
            canvas,
            fonts.bold,
            "NEW BEST",
            (cx, badge_y),
            theme.OK,
            text_color=theme.PANEL,
            pad=(16, 5),
        )
    elif best_m is not None:
        draw_text(
            canvas, fonts.bold, f"Best  {best_m:.1f} m", (cx, badge_y), theme.TEXT, center=True
        )
    if rival is not None:
        gap = result.distance_m - rival.target_m
        if gap > 0:
            text, color = f"You beat {rival.name} by {gap:.1f} m!", theme.OK
        else:
            text, color = f"{rival.name} is {-gap:.1f} m ahead", theme.WARN
        draw_text(canvas, fonts.bold, text, (cx, badge_y + 30), color, center=True)
    summary = trick_summary(tricks) if tricks is not None else None
    if summary is not None:
        y = badge_y + (56 if rival is not None else 32)
        draw_text(canvas, fonts.normal, summary, (cx, y), theme.TEXT_DIM, center=True)

    for button in buttons:
        button.draw(canvas, fonts)
