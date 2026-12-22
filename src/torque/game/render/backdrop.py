"""The landscape behind the track: sky, two mountain ranges and parallax hills with forests.

Purely cosmetic: none of this touches the physics. Shapes and plants follow the zone under
the camera (:func:`scenery_at`): rolling green hills in the meadows, flat-topped mesas and
cacti in the canyons. Light, sky and fog follow its :class:`Mood`. Every layer is tinted by
the daylight and sinks into fog with distance, which is what gives the view its depth.

The light comes from the sun on the right, so slopes that face right are lit.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pygame

from torque.game.render import textures
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.render.moods import MOODS, Mood, lit
from torque.game.ui import theme
from torque.physics.terrain import TerrainGenerator, ZoneKind

_STEP_PX = 8
_HILL_TILE_PX = (520.0, 420.0, 320.0)
"""Size of one repeat of the distant layers' texture, far to near: farther looks smoother."""
_HORIZON = 0.66
"""Height of the horizon on the screen."""
_CLOUD_PARALLAX = 0.04
_CLOUD_DRIFT = 6.0


def sun_position(size: tuple[int, int], mood: Mood = MOODS[ZoneKind.MEADOW]) -> tuple[float, float]:
    """Where the sun is drawn on a ``size`` screen, logical px."""
    return size[0] * mood.sun_x, size[1] * mood.sun_y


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


def _grey(level: float) -> theme.Color:
    v = max(0, min(255, round(level)))
    return (v, v, v)


@lru_cache(maxsize=256)
def tree_sprite(
    flora: theme.Flora, height: int, variant: int = 0
) -> tuple[pygame.Surface, pygame.Surface]:
    """A tree, cactus or shrub ``height`` px tall, its base at the bottom centre.

    Returns grey masks ``(foliage, trunk)`` to draw tinted with their colours: the sprites
    stay the same while a zone's colours fade into the next one, so nothing is redrawn
    mid-run (building ~300 coloured sprites during a fade dropped frames).
    """
    w, h = max(4, round(height * 0.8)), max(6, height)
    bw, bh = w * _K, h * _K
    leaves = pygame.Surface((bw, bh), pygame.SRCALPHA)
    wood = pygame.Surface((bw, bh), pygame.SRCALPHA)
    rng = random.Random(variant * 977 + 5)
    paint = {
        theme.Flora.PINES: _paint_pine,
        theme.Flora.BROADLEAF: _paint_broadleaf,
        theme.Flora.CACTI: _paint_cactus,
        theme.Flora.BARE: _paint_shrub,
    }[flora]
    paint(leaves, wood, rng)
    return (
        pygame.transform.smoothscale(leaves, (w, h)),
        pygame.transform.smoothscale(wood, (w, h)),
    )


def _paint_pine(leaves: pygame.Surface, wood: pygame.Surface, rng: random.Random) -> None:
    """A spruce: drooping boughs, each lit on its right and shadowed under the one above."""
    w, h = leaves.get_size()
    cx = w / 2
    pygame.draw.rect(wood, _grey(235), (cx - w * 0.035, h * 0.8, w * 0.07, h * 0.2))
    slim = rng.uniform(0.62, 0.95)
    tiers = 9
    for k in reversed(range(tiers)):
        t = (k + 1) / tiers
        top, bottom = h * (0.9 * t - 0.16), h * 0.9 * t
        half = w * 0.44 * slim * t**0.85
        left, right = half * rng.uniform(0.82, 1.08), half * rng.uniform(0.82, 1.08)
        droop = h * 0.035
        spine = (cx, top)
        dark = [spine, (cx - left, bottom + droop), (cx - left * 0.45, bottom - droop * 0.2),
                (cx, bottom + droop * 0.6)]  # fmt: skip
        light = [spine, (cx + right, bottom + droop), (cx + right * 0.45, bottom - droop * 0.2),
                 (cx, bottom + droop * 0.6)]  # fmt: skip
        pygame.draw.polygon(leaves, _grey(150 + 18 * (1 - t)), dark)
        pygame.draw.polygon(leaves, _grey(206 + 44 * (1 - t)), light)


def _paint_broadleaf(leaves: pygame.Surface, wood: pygame.Surface, rng: random.Random) -> None:
    """An oak: a forked trunk under a crown of leafy puffs lit from the upper right."""
    w, h = leaves.get_size()
    cx = w / 2
    trunk = [(cx - w * 0.055, h), (cx - w * 0.025, h * 0.5), (cx + w * 0.025, h * 0.5),
             (cx + w * 0.055, h)]  # fmt: skip
    pygame.draw.polygon(wood, _grey(235), trunk)
    for side in (-1, 1):
        pygame.draw.line(
            wood, _grey(225), (cx, h * 0.72), (cx + side * w * 0.16, h * 0.5), max(1, w // 28)
        )
    puffs: list[tuple[float, float, float]] = []
    puffs.append((cx, h * 0.38, w * 0.3))
    for k in range(20):
        # around the rim of a broad crown, then filling it in
        a, d = k * 2.4 + rng.uniform(-0.3, 0.3), 1.0 if k < 11 else math.sqrt(rng.random()) * 0.8
        puffs.append(
            (
                cx + math.cos(a) * d * w * 0.33,
                h * (0.37 - math.sin(a) * d * (0.24 if math.sin(a) > 0 else 0.13)),
                w * rng.uniform(0.1, 0.155),
            )
        )
    for x, y, r in puffs:
        pygame.draw.circle(leaves, _grey(148), (x, y + r * 0.18), r)
    puffs.sort(key=lambda p: p[0] - p[1])  # the most sunlit ones last
    for x, y, r in puffs:
        sun = max(0.0, min(1.0, 0.5 + (x - cx) / w * 0.9 + (h * 0.36 - y) / h * 1.6))
        pygame.draw.circle(leaves, _grey(164 + 50 * sun), (x + r * 0.1, y - r * 0.1), r * 0.86)
        pygame.draw.circle(leaves, _grey(176 + 78 * sun), (x + r * 0.27, y - r * 0.3), r * 0.48)


def _paint_cactus(leaves: pygame.Surface, _wood: pygame.Surface, rng: random.Random) -> None:
    """A saguaro: ribbed columns with one or two raised arms."""
    w, h = leaves.get_size()
    cx, arm = w / 2, w * 0.1

    def column(x: float, top: float, bottom: float, width: float) -> None:
        rect = pygame.Rect(round(x - width), round(top), round(width * 2), round(bottom - top))
        pygame.draw.rect(leaves, _grey(160), rect, border_radius=round(width))
        lit_side = pygame.Rect(round(x), round(top + width * 0.4), round(width * 0.75),
                               round(bottom - top - width * 0.6))  # fmt: skip
        pygame.draw.rect(leaves, _grey(248), lit_side, border_radius=round(width * 0.4))
        for k in (-0.45, 0.05, 0.5):
            pygame.draw.line(
                leaves, _grey(138), (x + k * width, top + width), (x + k * width, bottom), 1
            )

    lo, hi = rng.uniform(0.5, 0.62), rng.uniform(0.4, 0.52)
    for side, at in ((-1, lo), (1, hi)):
        x = cx + side * w * 0.27
        bar = pygame.Rect(round(min(cx, x)), round(h * at - arm * 0.8), round(w * 0.27),
                          round(arm * 1.6))  # fmt: skip
        pygame.draw.rect(leaves, _grey(150), bar)
        column(x, h * (at - rng.uniform(0.2, 0.3)), h * at + arm * 0.8, arm * 0.8)
    column(cx, h * 0.04, h, arm * 1.15)


def _paint_shrub(leaves: pygame.Surface, _wood: pygame.Surface, rng: random.Random) -> None:
    """Marsh reeds: a fan of tall blades, some with a seed head."""
    w, h = leaves.get_size()
    cx = w / 2
    for k in range(13):
        lean = (k / 12 - 0.5) * 1.1 + rng.uniform(-0.08, 0.08)
        tall = h * rng.uniform(0.5, 0.97) * (1 - abs(lean) * 0.4)
        root, tip = cx + lean * w * 0.25, (cx + lean * w * 0.72, h - tall)
        level = 150 + 95 * (k / 12)
        half = max(1.0, w * 0.018)
        pygame.draw.polygon(leaves, _grey(level), [(root - half, h), tip, (root + half, h)])
        if k % 3 == 1:
            head = pygame.Rect(0, 0, max(2, round(w * 0.05)), max(3, round(h * 0.13)))
            head.midtop = (round(tip[0]), round(tip[1]))
            pygame.draw.ellipse(leaves, _grey(level * 0.72), head)


@lru_cache(maxsize=32)
def _cloud_sprite(seed: int, width: int) -> pygame.Surface:
    """A white cumulus for the software canvas: a flat base with puffs rising in the middle."""
    rng = random.Random(seed)
    w, h = width * _K, round(width * 0.46) * _K
    big = pygame.Surface((w, h), pygame.SRCALPHA)
    big.fill((255, 255, 255, 0))
    base = h * 0.9
    n = rng.randint(5, 7)
    for i in range(n):
        t = (i + 0.5) / n
        r = w * (0.08 + 0.12 * math.sin(math.pi * t) ** 1.4) * rng.uniform(0.85, 1.15)
        pygame.draw.circle(big, (255, 255, 255, 215), (w * (0.12 + 0.76 * t), base - r), r)
    return pygame.transform.smoothscale(big, (w // _K, h // _K))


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
class _Range:
    """A mountain range: a peak in every cell of ``cell_px``, the tallest ``tall`` of the
    screen high."""

    parallax: float
    base: float
    tall: float
    cell_px: float
    fog: float
    salt: int


_RANGES = (
    _Range(0.025, 0.63, 0.24, 210, 0.62, 101),
    _Range(0.055, 0.655, 0.37, 400, 0.24, 202),
)


@dataclass(frozen=True)
class _HillLayer:
    depth: int  # 0 = far, 2 = near
    parallax: float  # fraction of camera motion this layer follows
    base: float  # baseline as a fraction of screen height
    amplitude_px: float
    wavelength_px: float
    tree_px: float  # tallest tree
    cell_px: float  # room for one tree
    fog: float  # how far its colour is lost in the fog


_LAYERS = (
    _HillLayer(0, 0.13, 0.60, 40, 880, 20, 11, 0.44),
    _HillLayer(1, 0.25, 0.67, 42, 640, 36, 19, 0.22),
    _HillLayer(2, 0.45, 0.76, 38, 440, 66, 36, 0.05),
)


class Backdrop:
    def __init__(self, size: tuple[int, int], seed: int = 0) -> None:
        self.size = size
        self.seed = seed
        rng = random.Random(seed)
        self._salt = rng.randrange(10_000)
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
        mood: Mood = MOODS[ZoneKind.MEADOW],
    ) -> None:
        """Paint the whole background. ``previous`` is the scenery being faded out, if any:
        trees switch to the new flora one by one rather than all at once."""
        h = self.size[1]
        cam_px = camera.cx * camera.ppm
        rise = camera.cy * camera.ppm
        horizon = h * _HORIZON + rise * 0.02
        canvas.sky(mood, horizon=horizon, scroll=cam_px, time=self.time)
        if not canvas.rich:
            self._draw_plain_clouds(canvas, cam_px, mood)
        for mountains in _RANGES:
            self._draw_mountains(canvas, mountains, cam_px, rise, scenery=scenery, mood=mood)
        for layer, phases in zip(_LAYERS, self._phases, strict=True):
            self._draw_hills(
                canvas,
                camera,
                layer,
                phases,
                scenery=scenery,
                previous=previous or scenery,
                mood=mood,
            )

    def _draw_plain_clouds(self, canvas: Canvas, cam_px: float, mood: Mood) -> None:
        w, h = self.size
        band = w + 600
        tint = theme.lerp_color(mood.cloud, mood.cloud_shade, 0.2)
        for k in range(5):
            width = round(130 + 130 * hash01(k, self._salt))
            x = hash01(k, self._salt + 1) * band - cam_px * _CLOUD_PARALLAX
            x = (x + self.time * _CLOUD_DRIFT) % band - 300
            y = h * (0.08 + 0.26 * hash01(k, self._salt + 2))
            canvas.image(_cloud_sprite(self._salt + k, width), (x, y), tint=tint)

    # ---- mountains ---------------------------------------------------------------------

    def _peaks(self, rng: _Range, lo: float, hi: float) -> list[tuple[float, float, float]]:
        """The peaks around [lo, hi] in layer space, as (position, height 0-1, half width)."""
        out = []
        salt = rng.salt + self._salt
        cells = range(math.floor(lo / rng.cell_px) - 2, math.ceil(hi / rng.cell_px) + 3)
        for i in cells:
            at = (i + 0.15 + 0.7 * hash01(i, salt)) * rng.cell_px
            tall = 0.34 + 0.66 * hash01(i, salt + 1) ** 1.4
            out.append((at, tall, rng.cell_px * (0.62 + 0.75 * tall)))
        return out

    def _draw_mountains(
        self,
        canvas: Canvas,
        spec: _Range,
        cam_px: float,
        rise: float,
        *,
        scenery: theme.Scenery,
        mood: Mood,
    ) -> None:
        w, h = self.size
        offset = cam_px * spec.parallax
        base = h * spec.base + rise * spec.parallax * 0.5
        amp = h * spec.tall * (1.0 - 0.18 * scenery.mesa)
        peaks = self._peaks(spec, offset, offset + w)
        us = np.array(anchored_columns(offset, w, [p for p, _, _ in peaks]))
        heights = np.zeros_like(us)
        for at, tall, half in peaks:
            t = np.clip(1.0 - np.abs(us - at) / half, 0.0, 1.0)
            # concave flanks for alps; steep walls under a flat top for mesas
            alp = tall * t**1.25
            mesa = tall * 0.8 * np.clip((t - 0.34) * 5.5, 0.0, 1.0) + 0.14 * t
            heights = np.maximum(heights, alp * (1 - scenery.mesa) + mesa * scenery.mesa)
        craggy = 1.0 - np.abs(np.sin(us * 0.041 + spec.salt))
        craggy += 0.5 * (1.0 - np.abs(np.sin(us * 0.103 + 1.7)))
        heights = amp * (heights + 0.055 * craggy * heights * (1.0 - 0.7 * scenery.mesa))
        ridge = list(zip((us - offset).tolist(), (base - heights).tolist(), strict=True))

        fog = min(0.9, spec.fog * (0.6 + 0.8 * mood.haze))
        lights = theme.lerp_color(lit(scenery.mountain, mood.light), mood.sun, 0.16)
        dark = theme.lerp_color(lit(scenery.mountain_shadow, mood.light), mood.high, 0.45)
        mix = theme.lerp_color
        canvas.peaks(
            ridge,
            base,
            color=mix(lights, mood.fog, fog),
            shade=mix(theme.shade(dark, 0.72), mood.fog, fog),
            snow=mix(mix(lit(scenery.snow, mood.light), mood.sun, 0.12), mood.fog, fog * 0.7),
            snow_px=amp * (1.02 - scenery.snowline) if scenery.snowline > 0.02 else 1e5,
            offset=offset,
        )
        # the feet of the range stand in fog
        band = amp * 0.62
        self._fog(canvas, base - band, band * 1.25, mood, 235)

    def _fog(self, canvas: Canvas, y: float, height: float, mood: Mood, alpha: int) -> None:
        w = float(self.size[0])
        mid = y + height
        canvas.gradient_strip(
            [(0.0, y), (w, y)], [(0.0, mid), (w, mid)], (*mood.fog, 0), (*mood.fog, alpha)
        )
        bottom = float(self.size[1])
        if mid < bottom:
            canvas.fill_rect(pygame.FRect(0, mid, w, bottom - mid), (*mood.fog, alpha))

    # ---- hills -------------------------------------------------------------------------

    @staticmethod
    def _hill_heights(
        us: np.ndarray, layer: _HillLayer, phases: Sequence[float], mesa: float
    ) -> np.ndarray:
        k = math.tau / layer.wavelength_px
        raw = (
            0.6 * np.sin(us * k + phases[0])
            + 0.3 * np.sin(us * k * 2.3 + phases[1])
            + 0.1 * np.sin(us * k * 5.1 + phases[2])
        )
        if mesa > 0:
            # steep sides, flat tops: squash the wave through a hard clamp
            flat = np.clip(raw * 2.6, -0.55, 0.5) + 0.04 * np.sin(us * k * 9.0)
            raw = raw * (1 - mesa) + flat * mesa
        heights: np.ndarray = layer.amplitude_px * raw
        return heights

    def _draw_hills(
        self,
        canvas: Canvas,
        camera: Camera,
        layer: _HillLayer,
        phases: Sequence[float],
        *,
        scenery: theme.Scenery,
        previous: theme.Scenery,
        mood: Mood,
    ) -> None:
        w, h = self.size
        own = (scenery.hill_far, scenery.hill_mid, scenery.hill_near)[layer.depth]
        fog = min(0.92, layer.fog * (0.5 + mood.haze))
        body = theme.lerp_color(lit(own, mood.light), mood.fog, fog)
        offset = camera.cx * camera.ppm * layer.parallax
        # follow the camera vertically a little, so climbing reveals more sky
        base = h * layer.base + camera.cy * camera.ppm * layer.parallax * 0.5
        us = np.array(anchored_columns(offset, w))
        heights = self._hill_heights(us, layer, phases, scenery.mesa)
        xs, ys = (us - offset).tolist(), (base - heights).tolist()
        ridge = list(zip(xs, ys, strict=True))
        self._draw_trees(
            canvas,
            layer,
            phases,
            offset=offset,
            base=base,
            scenery=scenery,
            previous=previous,
            mood=mood,
            hill=body,
        )
        canvas.pattern(
            [(xs[0], h + 2), *ridge, (xs[-1], h + 2)],
            textures.haze(),
            body,
            origin=(-offset, base),
            tile=_HILL_TILE_PX[layer.depth],
        )
        # sunlight rakes over the crest and dies out down the slope
        deep = (34.0, 46.0, 58.0)[layer.depth]
        glow = theme.lerp_color(theme.shade(body, 1.25), mood.sun, 0.45)
        under = [(x, y + deep) for x, y in ridge]
        canvas.gradient_strip(ridge, under, (*glow, 105), (*glow, 0))
        reach = layer.amplitude_px * (3.4, 3.0, 3.2)[layer.depth]
        self._fog(canvas, base - layer.amplitude_px * 0.2, reach, mood, (190, 130, 60)[layer.depth])

    def _draw_trees(
        self,
        canvas: Canvas,
        layer: _HillLayer,
        phases: Sequence[float],
        *,
        offset: float,
        base: float,
        scenery: theme.Scenery,
        previous: theme.Scenery,
        mood: Mood,
        hill: theme.Color,
    ) -> None:
        """A forest along the crest: thick in places, open in others."""
        fog = min(0.9, layer.fog * (0.5 + mood.haze))
        foliage = theme.lerp_color(theme.shade(lit(scenery.foliage, mood.light), 0.92), hill, 0.12)
        foliage = theme.lerp_color(theme.shade(foliage, 1.1), mood.fog, fog)
        foliage = theme.lerp_color(foliage, mood.sun, 0.06)
        trunk = theme.lerp_color(lit(scenery.trunk, mood.light), mood.fog, fog)
        cell = layer.cell_px
        salt = 31 + layer.depth
        first = math.floor(offset / cell) - 2
        cells = range(first, first + int(self.size[0] / cell) + 5)
        at = np.array([(i + hash01(i, salt + 5)) * cell for i in cells])
        ground = base - self._hill_heights(at, layer, phases, scenery.mesa)
        woods = np.sin(at / cell * 0.21 + phases[1]) + 0.6 * np.sin(at / cell * 0.083 + phases[2])
        k = canvas.scale
        for i, u, y, wood in zip(cells, at.tolist(), ground.tolist(), woods.tolist(), strict=True):
            flora = scenery.flora
            if previous.flora is not flora and hash01(i, salt + 9) > 0.5:
                flora = previous.flora
            sparse = flora in (theme.Flora.CACTI, theme.Flora.BARE)
            keep = 0.17 if sparse else 0.16 + 0.42 * max(0.0, wood)
            if hash01(i, salt) > keep:
                continue
            size = 0.55 + 0.45 * hash01(i, salt + 3)
            if sparse:
                size *= 0.75
            # quantised so the sprite cache stays small
            height = round(layer.tree_px * size / 4) * 4
            if height < 6:
                continue
            leaves, bark = tree_sprite(flora, round(height * k), int(hash01(i, salt + 7) * 3))
            box = (leaves.get_width() / k, leaves.get_height() / k)
            spot = (u - offset, y + height * 0.06 + 1)
            canvas.image(bark, spot, anchor="midbottom", size=box, tint=trunk)
            canvas.image(leaves, spot, anchor="midbottom", size=box, tint=foliage)
