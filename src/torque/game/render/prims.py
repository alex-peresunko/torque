"""Antialiased drawing primitives and cached decorative surfaces.

Everything here works in screen pixels. Shapes drawn every frame use ``pygame.gfxdraw``
(cheap AA edges); static decoration (panels, shadows, gradients, glows) is rendered once,
supersampled where it helps, and cached by its parameters.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from functools import lru_cache

import pygame
from pygame import gfxdraw

from torque.game.ui import theme

Point = tuple[float, float]
AnyColor = theme.Color | theme.RGBA

_SUPERSAMPLE = 3


_LIMIT = 16_000
"""gfxdraw takes signed 16-bit coordinates; keep every vertex well inside that range."""


def _ip(p: Point) -> tuple[int, int]:
    return (
        round(max(-_LIMIT, min(_LIMIT, p[0]))),
        round(max(-_LIMIT, min(_LIMIT, p[1]))),
    )


def _on_surface(surface: pygame.Surface, x0: float, y0: float, x1: float, y1: float) -> bool:
    """True if the box (x0, y0)-(x1, y1) overlaps the surface at all."""
    w, h = surface.get_size()
    return x1 >= 0 and y1 >= 0 and x0 <= w and y0 <= h


def clip_segment(
    a: Point, b: Point, box: tuple[float, float, float, float]
) -> tuple[Point, Point] | None:
    """Liang-Barsky: the part of segment a-b inside ``box`` (x0, y0, x1, y1), or None."""
    x0, y0, x1, y1 = box
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, a[0] - x0),
        (dx, x1 - a[0]),
        (-dy, a[1] - y0),
        (dy, y1 - a[1]),
    ):
        if p == 0.0:
            if q < 0.0:
                return None
            continue
        r = q / p
        if p < 0.0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return None
    return (a[0] + dx * t0, a[1] + dy * t0), (a[0] + dx * t1, a[1] + dy * t1)


# ---- per-frame shapes -------------------------------------------------------------------


def circle(
    surface: pygame.Surface,
    center: Point,
    radius: float,
    color: AnyColor,
    *,
    outline: AnyColor | None = None,
    outline_width: int = 1,
) -> None:
    """Filled AA circle with an optional outline ring."""
    cx, cy = center
    if not _on_surface(surface, cx - radius, cy - radius, cx + radius, cy + radius):
        return
    x, y = _ip(center)
    r = max(1, round(radius))
    if outline is not None and outline_width > 1:
        gfxdraw.filled_circle(surface, x, y, r, outline)
        gfxdraw.aacircle(surface, x, y, r, outline)
        inner = max(1, r - outline_width)
        gfxdraw.filled_circle(surface, x, y, inner, color)
        gfxdraw.aacircle(surface, x, y, inner, color)
        return
    gfxdraw.filled_circle(surface, x, y, r, color)
    gfxdraw.aacircle(surface, x, y, r, outline if outline is not None else color)


def ring(surface: pygame.Surface, center: Point, radius: float, color: AnyColor) -> None:
    cx, cy = center
    if not _on_surface(surface, cx - radius, cy - radius, cx + radius, cy + radius):
        return
    x, y = _ip(center)
    gfxdraw.aacircle(surface, x, y, max(1, round(radius)), color)


def polygon(surface: pygame.Surface, points: Sequence[Point], color: AnyColor) -> None:
    if len(points) < 3:
        return
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    if not _on_surface(surface, min(xs), min(ys), max(xs), max(ys)):
        return
    pts = [_ip(p) for p in points]
    gfxdraw.filled_polygon(surface, pts, color)
    gfxdraw.aapolygon(surface, pts, color)


def quad(a: Point, b: Point, width: float) -> list[Point]:
    """Corners of a ``width``-thick rectangle along the segment a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length * width / 2, dx / length * width / 2
    return [
        (a[0] + nx, a[1] + ny),
        (b[0] + nx, b[1] + ny),
        (b[0] - nx, b[1] - ny),
        (a[0] - nx, a[1] - ny),
    ]


def line(
    surface: pygame.Surface,
    a: Point,
    b: Point,
    width: float,
    color: AnyColor,
    *,
    round_caps: bool = True,
) -> None:
    """Thick AA line drawn as a polygon, with optional round caps.

    The segment is first clipped to the surface (plus a margin), so endpoints far off screen,
    such as flying debris, never reach gfxdraw's 16-bit coordinates.
    """
    w, h = surface.get_size()
    margin = width + 2
    clipped = clip_segment(a, b, (-margin, -margin, w + margin, h + margin))
    if clipped is None:
        return
    a, b = clipped
    if width <= 1.5:
        pygame.draw.aaline(surface, color, a, b)
        return
    polygon(surface, quad(a, b, width), color)
    if round_caps:
        circle(surface, a, width / 2, color)
        circle(surface, b, width / 2, color)


def polyline(
    surface: pygame.Surface, points: Sequence[Point], width: float, color: AnyColor
) -> None:
    if width <= 1.5:
        if len(points) >= 2:
            pygame.draw.aalines(surface, color, False, points)
        return
    for a, b in itertools.pairwise(points):
        line(surface, a, b, width, color)


def dashed_line(
    surface: pygame.Surface,
    a: Point,
    b: Point,
    width: float,
    color: AnyColor,
    *,
    dash: float = 10.0,
    gap: float = 7.0,
) -> None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    t = 0.0
    while t < length:
        end = min(length, t + dash)
        line(
            surface,
            (a[0] + ux * t, a[1] + uy * t),
            (a[0] + ux * end, a[1] + uy * end),
            width,
            color,
        )
        t = end + gap


def rotated(center: Point, offset: Point, angle: float) -> Point:
    """``offset`` (screen px, y-down) rotated by a world angle (CCW, y-up) around ``center``."""
    c, s = math.cos(angle), math.sin(angle)
    ox, oy = offset
    return center[0] + ox * c + oy * s, center[1] - ox * s + oy * c


# ---- cached surfaces ----------------------------------------------------------------------


@lru_cache(maxsize=256)
def rounded_rect_surface(
    size: tuple[int, int],
    radius: int,
    fill: AnyColor,
    border: AnyColor | None = None,
    border_width: int = 1,
) -> pygame.Surface:
    """A smooth-cornered rectangle, rendered supersampled and scaled down."""
    w, h = max(1, size[0]), max(1, size[1])
    k = _SUPERSAMPLE
    big = pygame.Surface((w * k, h * k), pygame.SRCALPHA)
    rect = big.get_rect()
    if border is not None:
        pygame.draw.rect(big, border, rect, border_radius=radius * k)
        inset = border_width * k
        inner_radius = max(0, radius - border_width) * k
        pygame.draw.rect(
            big, fill, rect.inflate(-2 * inset, -2 * inset), border_radius=inner_radius
        )
    else:
        pygame.draw.rect(big, fill, rect, border_radius=radius * k)
    return pygame.transform.smoothscale(big, (w, h))


def rounded_rect(
    surface: pygame.Surface,
    rect: pygame.Rect,
    fill: AnyColor,
    radius: int = 8,
    *,
    border: AnyColor | None = None,
    border_width: int = 1,
) -> None:
    image = rounded_rect_surface(rect.size, radius, fill, border, border_width)
    surface.blit(image, rect.topleft)


@lru_cache(maxsize=64)
def shadow_surface(size: tuple[int, int], radius: int, blur: int, alpha: int) -> pygame.Surface:
    """Soft drop shadow for a rounded rect of ``size``; it is ``2 * blur`` px larger."""
    w, h = size[0] + 2 * blur, size[1] + 2 * blur
    small_k = 4
    sw, sh = max(1, w // small_k), max(1, h // small_k)
    small = pygame.Surface((sw, sh), pygame.SRCALPHA)
    inner = pygame.Rect(0, 0, max(1, size[0] // small_k), max(1, size[1] // small_k))
    inner.center = (sw // 2, sh // 2)
    pygame.draw.rect(small, (0, 0, 0, alpha), inner, border_radius=max(0, radius // small_k))
    blurred = pygame.transform.gaussian_blur(small, max(1, blur // small_k))
    return pygame.transform.smoothscale(blurred, (w, h))


def drop_shadow(
    surface: pygame.Surface,
    rect: pygame.Rect,
    radius: int = 8,
    *,
    blur: int = 12,
    offset: tuple[int, int] = (0, 4),
    alpha: int = 110,
) -> None:
    image = shadow_surface(rect.size, radius, blur, alpha)
    surface.blit(image, (rect.x - blur + offset[0], rect.y - blur + offset[1]))


@lru_cache(maxsize=16)
def vertical_gradient(
    size: tuple[int, int], stops: tuple[tuple[float, theme.Color], ...]
) -> pygame.Surface:
    w, h = size
    strip = pygame.Surface((1, h))
    for y in range(h):
        strip.set_at((0, y), theme.gradient_at(stops, y / max(1, h - 1)))
    return pygame.transform.scale(strip, (w, h))


@lru_cache(maxsize=16)
def radial_glow(radius: int, color: theme.Color, alpha: int) -> pygame.Surface:
    """Soft round glow fading to transparent at ``radius``."""
    size = radius * 2
    glow = pygame.Surface((size, size), pygame.SRCALPHA)
    steps = max(8, radius // 3)
    for i in range(steps, 0, -1):
        t = i / steps
        a = round(alpha * (1 - t) ** 2)
        pygame.draw.circle(glow, (*color, a), (radius, radius), round(radius * t))
    return glow


@lru_cache(maxsize=4)
def vignette(size: tuple[int, int], strength: int = 70) -> pygame.Surface:
    """Darkened corners, drawn small and smooth-scaled up."""
    sw, sh = 64, 36
    small = pygame.Surface((sw, sh), pygame.SRCALPHA)
    cx, cy = (sw - 1) / 2, (sh - 1) / 2
    for y in range(sh):
        for x in range(sw):
            d = math.hypot((x - cx) / cx, (y - cy) / cy) / math.sqrt(2)
            a = round(strength * max(0.0, (d - 0.45) / 0.55) ** 1.6)
            small.set_at((x, y), (8, 12, 24, a))
    return pygame.transform.smoothscale(small, size)


def blurred_copy(surface: pygame.Surface, factor: int = 6) -> pygame.Surface:
    """Cheap blur of a whole frame: downscale, blur, upscale."""
    w, h = surface.get_size()
    small = pygame.transform.smoothscale(surface, (max(1, w // factor), max(1, h // factor)))
    small = pygame.transform.gaussian_blur(small, 2)
    return pygame.transform.smoothscale(small, (w, h))
