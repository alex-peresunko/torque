"""Decorative background for the Run scene: sky, sun, clouds, mountains and parallax hills.

Purely cosmetic: none of this touches the physics. Ridge shapes come from small seeded sums
of sines so they are cheap to evaluate for every few screen columns. The look follows the
zone under the camera (see :func:`scenery_at`): green rolling hills with trees in the
meadows, flat-topped mesas and cacti in the canyons, cross-faded between zones.

The light comes from the sun at the upper right, so slopes that face right are lit and
slopes that face left fall into shadow, on every layer.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import pygame

from torque.game.render import prims, textures
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.terrain import TerrainGenerator, ZoneKind

_STEP_PX = 8
_MOUNTAIN_TILE_PX = 420.0
_HILL_TILE_PX = (520.0, 420.0, 320.0)
"""Size of one repeat of the distant layers' texture, far to near: farther looks smoother."""

_SUN_AT = (0.8, 0.2)
"""Sun position as a fraction of the screen size."""


def sun_position(size: tuple[int, int]) -> tuple[float, float]:
    """Where the sun is drawn on a ``size`` screen, logical px."""
    return size[0] * _SUN_AT[0], size[1] * _SUN_AT[1]


_PEAK_PX = 520.0
"""Distance between the main mountain peaks."""
_MOUNTAIN_K = math.pi / _PEAK_PX
_CLOUD_PARALLAX = 0.04
_CLOUD_DRIFT = 6.0
_STREAK_PARALLAX = 0.015
_STREAK_DRIFT = 2.0
"""Every cloud shares one depth and drift, so the sky moves as a single layer."""


def hash01(i: int, salt: int = 0) -> float:
    """Deterministic pseudo-random value in [0, 1) for an integer cell."""
    x = (i * 374_761_393 + salt * 668_265_263 + 0x9E3779B9) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1_274_126_177) & 0xFFFFFFFF
    return (x ^ (x >> 16)) / 4_294_967_296


# ---- scenery per zone ------------------------------------------------------------------------

SCENERY: dict[ZoneKind, theme.Scenery] = {
    ZoneKind.MEADOW: theme.MEADOW_SCENERY,
    ZoneKind.HILLS: theme.HILLS_SCENERY,
    ZoneKind.ROCKS: theme.ROCKS_SCENERY,
    ZoneKind.BADLANDS: theme.BADLANDS_SCENERY,
    ZoneKind.CANYON: theme.CANYON_SCENERY,
    ZoneKind.JUMPS: theme.JUMPS_SCENERY,
    ZoneKind.CAVE: theme.CAVE_SCENERY,
    ZoneKind.RIVER: theme.RIVER_SCENERY,
    ZoneKind.ICE: theme.ICE_SCENERY,
    ZoneKind.BOG: theme.BOG_SCENERY,
    ZoneKind.GAUNTLET: theme.ROCKS_SCENERY,
}
_FADE_M = 24.0
"""Width of the cross-fade between the scenery of two neighbouring zones."""
_FADE_STEPS = 16


@lru_cache(maxsize=512)
def blend_scenery(a: ZoneKind, b: ZoneKind, step: int) -> theme.Scenery:
    """Scenery ``step / _FADE_STEPS`` of the way from zone kind ``a`` to ``b``."""
    sa, sb = SCENERY[a], SCENERY[b]
    t = step / _FADE_STEPS
    mix = theme.lerp_color
    return theme.Scenery(
        mountain=mix(sa.mountain, sb.mountain, t),
        mountain_shadow=mix(sa.mountain_shadow, sb.mountain_shadow, t),
        snow=mix(sa.snow, sb.snow, t),
        hill_far=mix(sa.hill_far, sb.hill_far, t),
        hill_mid=mix(sa.hill_mid, sb.hill_mid, t),
        hill_near=mix(sa.hill_near, sb.hill_near, t),
        foliage=mix(sa.foliage, sb.foliage, t),
        trunk=mix(sa.trunk, sb.trunk, t),
        flora=sa.flora if t < 0.5 else sb.flora,
        mesa=sa.mesa + (sb.mesa - sa.mesa) * t,
        snowline=sa.snowline + (sb.snowline - sa.snowline) * t,
    )


def scenery_at(generator: TerrainGenerator, x: float) -> tuple[theme.Scenery, theme.Scenery]:
    """The scenery at ``x`` and the one it fades from, so trees can switch one by one.

    Returns ``(blended, previous)``; away from zone edges both are the zone's own scenery.
    """
    zone = generator.zone_at(x)
    half = _FADE_M / 2
    if zone.index > 0 and x < zone.start + half:
        prev = generator.plan.zone(zone.index - 1)
        t = 0.5 + (x - zone.start) / _FADE_M
        step = round(t * _FADE_STEPS)
        return blend_scenery(prev.kind, zone.kind, step), SCENERY[prev.kind]
    if x > zone.end - half:
        nxt = generator.plan.zone(zone.index + 1)
        t = 0.5 - (zone.end - x) / _FADE_M
        step = round(t * _FADE_STEPS)
        return blend_scenery(zone.kind, nxt.kind, step), SCENERY[zone.kind]
    own = SCENERY[zone.kind]
    return own, own


# ---- sprites --------------------------------------------------------------------------------

_K = 3
"""Supersampling factor for cached sprites."""


_LIT: theme.Color = (255, 255, 255)
_MID: theme.Color = (220, 220, 220)
_DARK: theme.Color = (186, 186, 186)
"""Grey levels of a tree sprite's foliage; drawing it tinted gives it its colour."""


@lru_cache(maxsize=128)
def tree_sprite(flora: theme.Flora, height: int) -> tuple[pygame.Surface, pygame.Surface]:
    """A tree, cactus or shrub ``height`` px tall, its base at the bottom centre.

    Returns grey masks ``(foliage, trunk)`` to draw tinted with their colours: the sprites
    stay the same while a zone's colours fade into the next one, so nothing is redrawn
    mid-run (building ~300 coloured sprites during a fade dropped frames).
    """
    w, h = max(4, round(height * 0.8)), max(6, height)
    bw, bh = w * _K, h * _K
    big = pygame.Surface((bw, bh), pygame.SRCALPHA)
    wood = pygame.Surface((bw, bh), pygame.SRCALPHA)
    cx = bw / 2
    lit, color, dark, trunk = _LIT, _MID, _DARK, _LIT
    match flora:
        case theme.Flora.PINES:
            pygame.draw.rect(wood, trunk, (cx - bw * 0.05, bh * 0.8, bw * 0.1, bh * 0.2))
            tiers = ((0.0, 0.45, 0.30), (0.22, 0.66, 0.40), (0.44, 0.86, 0.50))
            for top, bottom, half in tiers:
                pts = [(cx, bh * top), (cx + bw * half, bh * bottom), (cx - bw * half, bh * bottom)]
                pygame.draw.polygon(big, dark, pts)
                pygame.draw.polygon(
                    big, lit, [(cx, bh * top), (cx + bw * half, bh * bottom), (cx, bh * bottom)]
                )
        case theme.Flora.BROADLEAF:
            pygame.draw.polygon(
                wood,
                trunk,
                [
                    (cx - bw * 0.06, bh),
                    (cx - bw * 0.03, bh * 0.5),
                    (cx + bw * 0.03, bh * 0.5),
                    (cx + bw * 0.06, bh),
                ],
            )
            puffs = ((0.0, 0.42, 0.3), (-0.2, 0.56, 0.22), (0.2, 0.54, 0.24), (0.04, 0.28, 0.22))
            for dx, dy, r in puffs:
                pygame.draw.circle(big, dark, (cx + dx * bw, dy * bh), r * bw)
            for dx, dy, r in puffs:
                pygame.draw.circle(
                    big,
                    color,
                    (cx + dx * bw + r * bw * 0.12, dy * bh - r * bw * 0.12),
                    r * bw * 0.84,
                )
            for dx, dy, r in puffs[2:]:
                pygame.draw.circle(
                    big, lit, (cx + dx * bw + r * bw * 0.28, dy * bh - r * bw * 0.3), r * bw * 0.5
                )
        case theme.Flora.CACTI:
            arm = bw * 0.09

            def stalk(x0: float, y0: float, x1: float, y1: float, c: theme.Color) -> None:
                rect = pygame.Rect(0, 0, round(abs(x1 - x0) + arm * 2), round(abs(y1 - y0) + arm))
                rect.midbottom = (round((x0 + x1) / 2), round(max(y0, y1)))
                pygame.draw.rect(big, c, rect, border_radius=round(arm))

            stalk(cx, bh, cx, bh * 0.05, dark)
            stalk(cx - bw * 0.28, bh * 0.58, cx - bw * 0.28, bh * 0.3, dark)
            stalk(cx + bw * 0.26, bh * 0.48, cx + bw * 0.26, bh * 0.2, dark)
            pygame.draw.rect(big, dark, (cx - bw * 0.28, bh * 0.5, bw * 0.28, arm * 1.4))
            pygame.draw.rect(big, dark, (cx, bh * 0.42, bw * 0.26, arm * 1.4))
            pygame.draw.rect(
                big, lit, (cx + arm * 0.1, bh * 0.05 + arm, arm * 0.7, bh * 0.9), border_radius=4
            )
            pygame.draw.rect(
                big,
                lit,
                (cx + bw * 0.26 + arm * 0.1, bh * 0.2 + arm, arm * 0.7, bh * 0.2),
                border_radius=4,
            )
        case theme.Flora.BARE:
            pygame.draw.ellipse(big, dark, (bw * 0.1, bh * 0.62, bw * 0.8, bh * 0.4))
            pygame.draw.ellipse(big, lit, (bw * 0.36, bh * 0.64, bw * 0.4, bh * 0.22))
    return (
        pygame.transform.smoothscale(big, (w, h)),
        pygame.transform.smoothscale(wood, (w, h)),
    )


@lru_cache(maxsize=16)
def haze_band(width: int, height: int, alpha: int) -> pygame.Surface:
    """Horizon haze: transparent at the top, ``alpha`` at the bottom."""
    strip = pygame.Surface((1, max(1, height)), pygame.SRCALPHA)
    for y in range(height):
        t = y / max(1, height - 1)
        strip.set_at((0, y), (*theme.HAZE, round(alpha * t * t * (3 - 2 * t))))
    return pygame.transform.scale(strip, (width, max(1, height)))


def _make_cloud(rng: random.Random, scale: float) -> pygame.Surface:
    """A cumulus: a flat shaded base, puffs rising in the middle and a sunlit top-right."""
    w, h = round(240 * scale), round(110 * scale)
    bw, bh = w * _K, h * _K
    big = pygame.Surface((bw, bh), pygame.SRCALPHA)
    base = bh * 0.86
    n = rng.randint(5, 7)
    puffs: list[tuple[float, float]] = []
    for i in range(n):
        t = (i + 0.5) / n
        r = bw * (0.09 + 0.12 * math.sin(math.pi * t) ** 1.4) * rng.uniform(0.85, 1.15)
        puffs.append((bw * (0.12 + 0.76 * t), r))
    capsule = pygame.Rect(0, 0, round(bw * 0.8), round(bh * 0.22))
    capsule.midbottom = (round(bw * 0.5), round(base))

    def shape(on: pygame.Surface, color: theme.Color, dx: float, dy: float, grow: float) -> None:
        pygame.draw.rect(on, color, capsule.move(dx, dy), border_radius=capsule.height // 2)
        for x, r in puffs:
            pygame.draw.circle(on, color, (x + dx, base - r * 0.7 + dy), r * grow)

    shape(big, theme.CLOUD_SHADE, 0, 0, 1.0)
    lit = pygame.Surface((bw, bh), pygame.SRCALPHA)
    shape(lit, theme.CLOUD_LIGHT, bw * 0.012, -bh * 0.075, 0.97)
    shape(lit, theme.CLOUD, 0, -bh * 0.045, 0.95)
    # the sunlit puffs fade softly into the shaded base instead of stopping at a line
    lit.blit(
        _fade_down(bw, bh, base - bh * 0.5, base - bh * 0.02), (0, 0), None, pygame.BLEND_RGBA_MULT
    )
    big.blit(lit, (0, 0))
    image = pygame.transform.smoothscale(big, (w, h))
    return image


def _fade_down(width: int, height: int, start: float, end: float) -> pygame.Surface:
    """White, opaque above ``start`` and fading smoothly to clear at ``end``."""
    strip = pygame.Surface((1, height), pygame.SRCALPHA)
    for y in range(height):
        t = min(1.0, max(0.0, (y - start) / (end - start)))
        strip.set_at((0, y), (255, 255, 255, round(255 * (1 - t * t * (3 - 2 * t)))))
    return pygame.transform.scale(strip, (width, height))


def _make_streak(rng: random.Random, scale: float = 1.0) -> pygame.Surface:
    """A thin, faint cirrus streak high in the sky, ``scale`` times its logical size."""
    w, h = round(rng.randint(220, 380) * scale), round(rng.randint(14, 22) * scale)
    image = pygame.Surface((w, h), pygame.SRCALPHA)
    image.fill((*theme.CLOUD_STREAK, 0))  # so blurred edges fade to white, not black
    pygame.draw.ellipse(image, (*theme.CLOUD_STREAK, 255), (h, h * 0.3, w - 2 * h, h * 0.4))
    pygame.draw.ellipse(image, (*theme.CLOUD_STREAK, 255), (w * 0.3, h * 0.15, w * 0.35, h * 0.45))
    image = pygame.transform.gaussian_blur(image, max(1, round(3 * scale)))
    image.set_alpha(rng.randint(90, 140))
    return image


# ---- layers ---------------------------------------------------------------------------------


def anchored_columns(offset: float, width: int, extra: Sequence[float] = ()) -> list[float]:
    """Layer-space sample positions covering the screen for a layer scrolled by ``offset``.

    Samples sit on a fixed grid in layer space (plus any ``extra`` positions, such as peak
    tips), never on fixed screen columns: the ridge then slides as one rigid shape instead
    of being re-sampled, which would make peaks wobble as the camera moves.
    """
    first = math.floor(offset / _STEP_PX) - 1
    last = math.ceil((offset + width) / _STEP_PX) + 1
    us: list[float] = [float(k * _STEP_PX) for k in range(first, last + 1)]
    lo, hi = us[0], us[-1]
    us += [u for u in extra if lo < u < hi]
    us.sort()
    return us


@dataclass(frozen=True)
class _HillLayer:
    depth: int  # 0 = far, 2 = near
    parallax: float  # fraction of camera motion this layer follows
    base: float  # baseline as a fraction of screen height
    amplitude_px: float
    wavelength_px: float
    tree_px: float  # tallest tree, 0 for none
    tree_mix: float  # how far tree colours lean toward the hill colour (distance)


_LAYERS = (
    _HillLayer(0, 0.14, 0.53, 62, 880, 18, 0.55),
    _HillLayer(1, 0.26, 0.61, 50, 620, 30, 0.3),
    _HillLayer(2, 0.45, 0.71, 40, 420, 46, 0.0),
)


@dataclass
class _Cloud:
    seed: float
    """Seeds the cloud's shape, so it can be rebuilt identically at another pixel density."""
    size: float
    x: float  # px in a wrapped band
    y: float
    parallax: float
    speed: float  # px per second drift
    streak: bool = False
    image: pygame.Surface | None = None


class Backdrop:
    def __init__(self, size: tuple[int, int], seed: int = 0) -> None:
        self.size = size
        w, h = size
        rng = random.Random(seed)
        self._band = w + 600
        self.streaks = [
            _Cloud(
                rng.random(),
                1.0,
                rng.uniform(0, self._band),
                rng.uniform(h * 0.04, h * 0.2),
                _STREAK_PARALLAX,
                _STREAK_DRIFT,
                streak=True,
            )
            for _ in range(4)
        ]
        self.clouds = [
            _Cloud(
                rng.random(),
                rng.uniform(0.5, 1.1),
                rng.uniform(0, self._band),
                rng.uniform(h * 0.06, h * 0.34),
                _CLOUD_PARALLAX,
                _CLOUD_DRIFT,
            )
            for _ in range(6)
        ]
        self.clouds.sort(key=lambda c: c.size)  # small (far-looking) ones behind
        self.sky = pygame.Surface((1, 1))
        self._art_scale = 0.0
        self._mountain_phase = (rng.uniform(0, math.tau), rng.uniform(0, math.tau))
        self._phases = [[rng.uniform(0, math.tau) for _ in range(3)] for _ in _LAYERS]
        self.time = 0.0

    def update(self, dt: float) -> None:
        self.time += dt

    def draw(
        self,
        canvas: Canvas,
        camera: Camera,
        scenery: theme.Scenery = theme.MEADOW_SCENERY,
        previous: theme.Scenery | None = None,
    ) -> None:
        """Paint the whole background. ``previous`` is the scenery being faded out, if any:
        trees switch to the new flora one by one rather than all at once."""
        k = canvas.scale
        self._paint_art(k)
        canvas.image(self.sky, (0, 0), size=self.size)
        cam_px = camera.cx * camera.ppm
        rise = camera.cy * camera.ppm
        for streak in self.streaks:
            x = (streak.x - cam_px * streak.parallax + self.time * streak.speed) % self._band
            self._draw_cloud(canvas, streak, (x - 300, streak.y + rise * 0.01))
        self._draw_mountains(canvas, cam_px, rise, scenery)
        for cloud in self.clouds:
            x = (cloud.x - cam_px * cloud.parallax + self.time * cloud.speed) % self._band - 300
            self._draw_cloud(canvas, cloud, (x, cloud.y + rise * cloud.parallax * 0.5))
        previous = previous or scenery
        for layer, phases in zip(_LAYERS, self._phases, strict=True):
            self._draw_hills(canvas, camera, layer, phases, scenery=scenery, previous=previous)

    def _paint_art(self, scale: float) -> None:
        """(Re)build the sky and clouds at ``scale`` device pixels per logical pixel."""
        if scale == self._art_scale:
            return
        self._art_scale = scale
        self.sky = _paint_sky(self.size, scale)
        for cloud in (*self.streaks, *self.clouds):
            shape = random.Random(cloud.seed)
            cloud.image = (
                _make_streak(shape, scale)
                if cloud.streak
                else _make_cloud(shape, cloud.size * scale)
            )

    def _draw_cloud(self, canvas: Canvas, cloud: _Cloud, pos: tuple[float, float]) -> None:
        assert cloud.image is not None, "painted by _paint_art"
        w, h = cloud.image.get_size()
        canvas.image(cloud.image, pos, size=(w / self._art_scale, h / self._art_scale))

    # ---- mountains ---------------------------------------------------------------------

    def _mountain_height(self, u: float, amp: float, mesa: float) -> float:
        p0, p1 = self._mountain_phase
        r1 = 1 - abs(math.sin(u * _MOUNTAIN_K + p0))
        r2 = 1 - abs(math.sin(u * _MOUNTAIN_K * 2.3 + p1))
        r0 = 0.5 + 0.5 * math.sin(u * _MOUNTAIN_K * 0.37 + p1 * 2)
        ridge: float = (0.5 + 0.5 * r0) * (0.74 * r1**1.5 + 0.26 * r2**1.2)
        if mesa > 0:
            ridge = ridge * (1 - mesa) + min(1.0, ridge * 1.9) * 0.62 * mesa
        return amp * ridge

    def _draw_mountains(
        self, canvas: Canvas, cam_px: float, rise: float, scenery: theme.Scenery
    ) -> None:
        w, h = self.size
        parallax = 0.05
        offset = cam_px * parallax
        base = h * 0.6 + rise * parallax * 0.5
        amp = h * 0.3
        mesa = scenery.mesa
        us = anchored_columns(offset, w, self._mountain_tips(offset, w))
        heights = [self._mountain_height(u, amp, mesa) for u in us]
        ridge = [(u - offset, base - hh) for u, hh in zip(us, heights, strict=True)]
        bottom = h + 2
        canvas.pattern(
            [(ridge[0][0], bottom), *ridge, (ridge[-1][0], bottom)],
            textures.crag(),
            scenery.mountain,
            origin=(-offset, base),
            tile=_MOUNTAIN_TILE_PX,
        )

        # snow caps: the part of every peak above the snowline, with a ragged lower edge
        if scenery.snowline > 0.02:
            line_h = amp * (1 - scenery.snowline)
            run: list[tuple[float, float, float]] = []
            for (sx, top), hh in zip(ridge, heights, strict=True):
                if hh > line_h - 4:
                    jag = 7 * math.sin((sx + offset) * 0.09) + 5 * math.sin((sx + offset) * 0.23)
                    run.append((sx, top, max(top, base - line_h + jag)))
                elif run:
                    self._snow(canvas, run, scenery.snow)
                    run = []
            if run:
                self._snow(canvas, run, scenery.snow)

        # the shadowed (left-facing) side of every main peak
        p0, _ = self._mountain_phase
        k = _MOUNTAIN_K
        n0 = math.floor((offset - 200) * k / math.pi + p0 / math.pi)
        n1 = math.ceil((offset + w + 200) * k / math.pi + p0 / math.pi)
        shadow = (*theme.shade(scenery.mountain_shadow, 0.78), 70)
        for n in range(n0, n1 + 1):
            peak_u = (n * math.pi - p0) / k
            valley_u = ((n - 0.5) * math.pi - p0) / k
            peak_x, valley_x = peak_u - offset, valley_u - offset
            if peak_x < -200 or valley_x > w + 200:
                continue
            pts: list[tuple[float, float]] = [(valley_x, bottom)]
            steps = 14
            for i in range(steps + 1):
                px = valley_x + (peak_x - valley_x) * i / steps
                pts.append((px, base - self._mountain_height(px + offset, amp, mesa)))
            crease = peak_x + (peak_x - valley_x) * 0.35
            pts.append((crease, bottom))
            canvas.polygon(pts, shadow)

        band = round(amp * 0.8)
        canvas.image(haze_band(w, band, 170), (0, base - band * 0.5))
        fill = theme.lerp_color(scenery.mountain, theme.HAZE, 170 / 255)
        canvas.fill_rect(pygame.FRect(0, base + band * 0.5 - 1, w, max(0, h - base)), fill)

    def _mountain_tips(self, offset: float, width: int) -> list[float]:
        """Layer-space positions of the sharp tips of both ridge octaves near the view."""
        p0, p1 = self._mountain_phase
        tips: list[float] = []
        for k, phase in ((_MOUNTAIN_K, p0), (_MOUNTAIN_K * 2.3, p1)):
            n0 = math.floor(((offset - _STEP_PX) * k + phase) / math.pi)
            n1 = math.ceil(((offset + width + _STEP_PX) * k + phase) / math.pi)
            tips += [(n * math.pi - phase) / k for n in range(n0, n1 + 1)]
        return tips

    @staticmethod
    def _snow(canvas: Canvas, run: list[tuple[float, float, float]], color: theme.Color) -> None:
        if len(run) < 2:
            return
        top = [(x, t) for x, t, _ in run]
        bottom = [(x, b) for x, _, b in reversed(run)]
        canvas.polygon([*top, *bottom], color)

    # ---- hills -------------------------------------------------------------------------

    def _hill_height(self, u: float, layer: _HillLayer, phases: list[float], mesa: float) -> float:
        k = math.tau / layer.wavelength_px
        raw = (
            0.6 * math.sin(u * k + phases[0])
            + 0.3 * math.sin(u * k * 2.3 + phases[1])
            + 0.1 * math.sin(u * k * 5.1 + phases[2])
        )
        if mesa > 0:
            # steep sides, flat tops: squash the wave through a hard clamp
            flat = max(-0.55, min(0.5, raw * 2.6)) + 0.04 * math.sin(u * k * 9.0)
            raw = raw * (1 - mesa) + flat * mesa
        return layer.amplitude_px * raw

    def _draw_hills(
        self,
        canvas: Canvas,
        camera: Camera,
        layer: _HillLayer,
        phases: list[float],
        *,
        scenery: theme.Scenery,
        previous: theme.Scenery,
    ) -> None:
        w, h = self.size
        color = (scenery.hill_far, scenery.hill_mid, scenery.hill_near)[layer.depth]
        offset_x = camera.cx * camera.ppm * layer.parallax
        # follow the camera vertically a little, so climbing reveals more sky
        base = h * layer.base + camera.cy * camera.ppm * layer.parallax * 0.5
        ridge = [
            (u - offset_x, base - self._hill_height(u, layer, phases, scenery.mesa))
            for u in anchored_columns(offset_x, w)
        ]
        canvas.pattern(
            [(ridge[0][0], h + 2), *ridge, (ridge[-1][0], h + 2)],
            textures.haze(),
            color,
            origin=(-offset_x, base),
            tile=_HILL_TILE_PX[layer.depth],
        )
        self._draw_hill_light(canvas, ridge, color, scenery.mesa, layer.depth)
        if layer.tree_px:
            self._draw_trees(
                canvas,
                layer,
                phases,
                offset_x=offset_x,
                base=base,
                scenery=scenery,
                previous=previous,
                hill=color,
            )
        band = round(layer.amplitude_px * 2.2)
        alpha = (150, 110, 60)[layer.depth]
        canvas.image(haze_band(w, band, alpha), (0, base + layer.amplitude_px * 0.2))
        fill_top = base + layer.amplitude_px * 0.2 + band
        if fill_top < h:
            canvas.fill_rect(
                pygame.FRect(0, fill_top - 1, w, h - fill_top + 1),
                theme.lerp_color(color, theme.HAZE, alpha / 255),
            )

    @staticmethod
    def _draw_hill_light(
        canvas: Canvas,
        ridge: Sequence[tuple[float, float]],
        color: theme.Color,
        mesa: float,
        depth: int,
    ) -> None:
        """A sunlit band under every right-facing slope, a shadow under left-facing ones."""
        lit = theme.shade(color, 1.12)
        dark = theme.shade(color, 0.9)
        thick = (5.0, 7.0, 9.0)[depth] * (1 + mesa)
        # one polygon per run of slopes facing the same way, deeper where they are steeper
        run: list[tuple[float, float, float]] = []
        tone: theme.Color | None = None
        for a, b in itertools.pairwise(ridge):
            slope = (b[1] - a[1]) / max(1.0, b[0] - a[0])
            here = None if abs(slope) < 0.08 else lit if slope > 0 else dark
            if here is not tone and run:
                Backdrop._light_band(canvas, run, tone)
                run = []
            tone = here
            if here is not None:
                t = min(1.0, abs(slope) * 2.5) * thick
                if not run:
                    run.append((a[0], a[1], t))
                run.append((b[0], b[1], t))
        if run:
            Backdrop._light_band(canvas, run, tone)

    @staticmethod
    def _light_band(
        canvas: Canvas, run: list[tuple[float, float, float]], tone: theme.Color | None
    ) -> None:
        if tone is None or len(run) < 2:
            return
        top = [(x, y) for x, y, _ in run]
        bottom = [(x, y + t) for x, y, t in reversed(run)]
        canvas.polygon([*top, *bottom], tone)

    def _draw_trees(
        self,
        canvas: Canvas,
        layer: _HillLayer,
        phases: list[float],
        *,
        offset_x: float,
        base: float,
        scenery: theme.Scenery,
        previous: theme.Scenery,
        hill: theme.Color,
    ) -> None:
        w = self.size[0]
        cell = 30.0 + 10 * layer.depth
        foliage = theme.lerp_color(scenery.foliage, hill, layer.tree_mix)
        foliage = theme.lerp_color(foliage, theme.HAZE, 0.15 * (2 - layer.depth))
        trunk = theme.lerp_color(scenery.trunk, hill, layer.tree_mix)
        lit = theme.shade(foliage, 1.16)
        first = math.floor(offset_x / cell)
        salt = 31 + layer.depth
        for i in range(first, first + int(w / cell) + 3):
            r = hash01(i, salt)
            if r > 0.42:
                continue
            u = i * cell + hash01(i, salt + 5) * cell
            sx = u - offset_x
            ground = base - self._hill_height(u, layer, phases, scenery.mesa)
            flora = scenery.flora
            if previous.flora is not flora and hash01(i, salt + 9) > 0.5:
                flora = previous.flora
            if flora is theme.Flora.CACTI and r > 0.2:
                continue  # sparse in the desert
            size = 0.6 + 0.4 * hash01(i, salt + 3)
            # quantised so the sprite cache stays small
            height = round(layer.tree_px * size / 3) * 3
            if height < 6:
                continue
            k = canvas.scale
            leaves, wood = tree_sprite(flora, round(height * k))
            box = (leaves.get_width() / k, leaves.get_height() / k)
            at = (sx, ground + 3)
            canvas.image(wood, at, anchor="midbottom", size=box, tint=trunk)
            canvas.image(leaves, at, anchor="midbottom", size=box, tint=lit)


def _paint_sky(size: tuple[int, int], scale: float = 1.0) -> pygame.Surface:
    """Gradient sky with the sun, its glow and faint rays baked in, at ``scale`` px per
    logical px."""
    w, h = round(size[0] * scale), round(size[1] * scale)
    size = (w, h)
    sky = prims.vertical_gradient(size, theme.SKY_STOPS).copy()
    sun = (round(w * _SUN_AT[0]), round(h * _SUN_AT[1]))
    rays = pygame.Surface(size, pygame.SRCALPHA)
    reach = math.hypot(w, h)
    for k in range(9):
        a = math.radians(200 + k * 17 + 5 * math.sin(k * 2.1))
        spread = math.radians(3.5 + 2 * (k % 3))
        prims.polygon(
            rays,
            [
                sun,
                (sun[0] + math.cos(a - spread) * reach, sun[1] - math.sin(a - spread) * reach),
                (sun[0] + math.cos(a + spread) * reach, sun[1] - math.sin(a + spread) * reach),
            ],
            (*theme.SUN, 10),
        )
    sky.blit(rays, (0, 0))
    for radius, alpha in ((round(380 * scale), 70), (round(150 * scale), 150)):
        glow = prims.radial_glow(radius, theme.SUN, alpha)
        sky.blit(glow, (sun[0] - radius, sun[1] - radius))
    prims.circle(sky, sun, 38 * scale, theme.lerp_color(theme.SUN, (255, 255, 255), 0.2))
    prims.circle(sky, sun, 32 * scale, (255, 252, 236))
    return sky
