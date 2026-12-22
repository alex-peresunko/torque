"""Procedural detail textures for :meth:`Canvas.pattern` (ADR 0008).

Each texture is grey, averages 128 and repeats seamlessly: the canvas multiplies a fill
colour by ``2 * grey``, so mid-grey leaves the colour as it is and the texture only adds
detail (grain, sediment, blades, cracks) around it. Noise is made in Fourier space, which
makes it periodic, so tiles join without seams. Everything is built once, from fixed seeds.
"""

from __future__ import annotations

import functools

import numpy as np
import pygame

SIZE = 512
"""Texture side in pixels; one repeat spans a few metres of world."""

_Array = np.ndarray


def _noise(seed: int, beta: float, stretch: tuple[float, float] = (1.0, 1.0)) -> _Array:
    """Tileable noise with a 1/f^beta spectrum, zero mean, unit deviation.

    ``stretch`` (x, y) above 1 damps detail along that axis, elongating features along it.
    """
    rng = np.random.default_rng(seed)
    white = rng.standard_normal((SIZE, SIZE))
    f = np.fft.fftfreq(SIZE)
    fy, fx = np.meshgrid(f, f, indexing="ij")
    k = np.hypot(fx * stretch[0], fy * stretch[1])
    k[0, 0] = 1.0
    spectrum = np.fft.fft2(white) / k ** (beta / 2)
    spectrum[0, 0] = 0.0
    out = np.real(np.fft.ifft2(spectrum))
    return (out - out.mean()) / (out.std() or 1.0)


def _pebbles(seed: int, count: int, radius: tuple[float, float], flat: float = 0.65) -> _Array:
    """Shading of small buried stones: lit top-right, dark rim and shadow below, 0 elsewhere."""
    rng = np.random.default_rng(seed)
    out = np.zeros((SIZE, SIZE))
    ys, xs = np.mgrid[0:SIZE, 0:SIZE]
    for _ in range(count):
        cx, cy = rng.uniform(0, SIZE, 2)
        rx = rng.uniform(*radius)
        ry = rx * flat * rng.uniform(0.8, 1.2)
        span = int(rx + 3)
        x0, y0 = int(cx) - span, int(cy) - span
        sl = (np.arange(y0, y0 + 2 * span) % SIZE)[:, None], (np.arange(x0, x0 + 2 * span) % SIZE)
        dx = (xs[: 2 * span, : 2 * span] + x0 - cx) / rx
        dy = (ys[: 2 * span, : 2 * span] + y0 - cy) / ry
        d = np.hypot(dx, dy)
        inside = np.clip((1.0 - d) * rx, 0.0, 1.0)  # antialiased edge
        light = np.clip(0.55 * dx - 0.8 * dy, -1.0, 1.0)  # facing the sun (up-right)
        shadow = np.clip(1.0 - np.hypot(dx + 0.15, (dy - 0.45) * 1.3), 0.0, 1.0)
        tone = inside * (0.35 + 0.9 * light) - (1 - inside) * shadow * 0.9
        out[sl] += tone
    return out


def _to_surface(value: _Array, contrast: float) -> pygame.Surface:
    """Grey surface of ``128 + contrast * value``, re-centred so the mean stays 128."""
    grey = 128.0 + contrast * (value - value.mean())
    grey = np.clip(np.round(grey), 0, 255).astype(np.uint8)
    rgb = np.repeat(grey.T[:, :, None], 3, axis=2)  # pygame arrays are indexed [x, y]
    return pygame.surfarray.make_surface(rgb)


@functools.cache
def soil() -> pygame.Surface:
    """Earth in section: crumbly clods, faint sediment bands, grit and buried pebbles."""
    lumps = _noise(11, 2.6)
    crumbs = _noise(15, 1.3)
    sediment = _noise(12, 2.2, stretch=(4.0, 1.0))
    grit = _noise(13, 0.3)
    stones = _pebbles(14, 110, (4.0, 12.0))
    value = 0.45 * lumps + 0.4 * crumbs + 0.3 * sediment + 0.22 * grit + 2.2 * stones
    return _to_surface(value, 20.0)


@functools.cache
def grass() -> pygame.Surface:
    """A grass cap seen from the side: dense upright blades over darker gaps."""
    blades = _noise(21, 1.6, stretch=(1.0, 9.0))
    clumps = _noise(22, 2.6)
    fine = _noise(23, 0.6, stretch=(1.0, 4.0))
    return _to_surface(0.6 * blades + 0.35 * clumps + 0.3 * fine, 26.0)


@functools.cache
def grit() -> pygame.Surface:
    """Bare stony or sandy surface: fine grain with soft wind ripples and a few stones."""
    ripples = _noise(31, 2.2, stretch=(5.0, 1.0))
    grain = _noise(32, 0.2)
    stones = _pebbles(33, 40, (2.0, 5.0))
    return _to_surface(0.45 * ripples + 0.4 * grain + 0.9 * stones, 18.0)


def _cracks(seed: int, width: float) -> _Array:
    """Thin, branching dark lines (where smooth noise crosses zero), 1 on a line."""
    n = _noise(seed, 4.4)
    gy, gx = np.gradient(n)
    slope: _Array = np.hypot(gx, gy) + 1e-6
    out: _Array = np.clip(1.0 - np.abs(n) / slope / width, 0.0, 1.0)
    return out


@functools.cache
def rock() -> pygame.Surface:
    """Weathered stone: broad mottling, pitting and cracks with a lit lip."""
    mottle = _noise(41, 2.4)
    pits = _noise(43, 0.8)
    cracks = np.maximum(_cracks(42, 1.6), 0.6 * _cracks(44, 1.1))
    lip = np.roll(cracks, (-2, 2), axis=(0, 1))  # the edge above-right catches the sun
    value = 0.6 * mottle + 0.3 * pits - 2.6 * cracks + 0.9 * np.clip(lip - cracks, 0.0, 1.0)
    return _to_surface(value, 22.0)


@functools.cache
def crag() -> pygame.Surface:
    """Distant mountainside: mottled rock with erosion streaks running down the slopes."""
    mottle = _noise(61, 2.6)
    gullies = _noise(62, 1.8, stretch=(1.0, 6.0))
    return _to_surface(0.55 * mottle + 0.5 * gullies, 15.0)


@functools.cache
def haze() -> pygame.Surface:
    """Soft variation for distant hills, faint enough to read as far away."""
    return _to_surface(0.6 * _noise(51, 3.0) + 0.4 * _noise(52, 1.4), 6.0)


def _worley(seed: int, cells: int) -> _Array:
    """Tileable distance to the nearest of ``cells``² jittered points, 1 at a point."""
    rng = np.random.default_rng(seed)
    jitter = rng.uniform(0.0, 1.0, (cells, cells, 2))
    axis = np.arange(SIZE) / SIZE * cells
    ys, xs = np.meshgrid(axis, axis, indexing="ij")
    cy, cx = np.floor(ys).astype(int), np.floor(xs).astype(int)
    nearest = np.full((SIZE, SIZE), 9.0)
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            point = jitter[(cy + oy) % cells, (cx + ox) % cells]
            dy = cy + oy + point[..., 0] - ys
            dx = cx + ox + point[..., 1] - xs
            nearest = np.minimum(nearest, np.hypot(dx, dy))
    out: _Array = np.clip(1.0 - nearest, 0.0, 1.0)
    return out


@functools.cache
def sky_noise() -> _Array:
    """RGBA noise the sky shader builds clouds from: smooth, billowing, fine and broad."""

    def unit(value: _Array) -> _Array:
        """Spread over 0..1 by its own range, clipping the outliers."""
        lo, hi = np.percentile(value, (1, 99))
        out: _Array = np.clip((value - lo) / (hi - lo), 0.0, 1.0)
        return out

    billows = 0.6 * _worley(71, 5) + 0.27 * _worley(72, 11) + 0.13 * _worley(73, 23)
    channels = (unit(_noise(74, 3.0)), unit(billows), unit(_noise(75, 1.8)), unit(_noise(76, 3.6)))
    return np.ascontiguousarray((np.stack(channels, axis=2) * 255).astype(np.uint8))


@functools.cache
def ridges() -> pygame.Surface:
    """Folded mountainside as heights: sharp crests and gullies, for the relief of peaks."""
    folds = 1.0 - np.abs(_noise(81, 3.4))
    spurs = 1.0 - np.abs(_noise(82, 2.8))
    return _to_surface(0.7 * folds + 0.45 * spurs + 0.05 * _noise(83, 1.2), 46.0)


ALL = (soil, grass, grit, rock, crag, haze, ridges)
"""Every detail texture, so a renderer can prepare them all before the first frame."""
