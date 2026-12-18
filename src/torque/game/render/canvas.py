"""What painters draw on (ADR 0008).

Coordinates are floats in logical pixels, y down. ``SurfaceCanvas`` draws into a
``pygame.Surface`` with the antialiased primitives in :mod:`prims` (tests, CI, ``--software``);
``GLCanvas`` (``render/gl``) draws the same calls on the GPU at the display's full resolution.

Images passed to :meth:`Canvas.image` must not change after they are first drawn: the GPU
backend uploads each surface once. Draw changing content as shapes, or into a :meth:`group`.
"""

from __future__ import annotations

import math
import weakref
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Literal

import pygame

from torque.game.render import prims
from torque.game.ui import theme

Point = tuple[float, float]
AnyColor = theme.Color | theme.RGBA
RectLike = pygame.Rect | pygame.FRect
"""Rects may be fractional: the GPU canvas places them between pixels."""
Anchor = Literal[
    "topleft",
    "topright",
    "bottomleft",
    "bottomright",
    "midtop",
    "midbottom",
    "midleft",
    "midright",
    "center",
]


def as_rect(rect: RectLike) -> pygame.Rect:
    """The whole-pixel rect nearest ``rect``."""
    if isinstance(rect, pygame.Rect):
        return rect
    left, top = round(rect.left), round(rect.top)
    return pygame.Rect(left, top, round(rect.right) - left, round(rect.bottom) - top)


def anchored(size: tuple[float, float], pos: Point, anchor: Anchor) -> Point:
    """Top-left corner of a ``size`` box whose ``anchor`` point is at ``pos``."""
    w, h = size
    x, y = pos
    if anchor in ("topright", "bottomright", "midright"):
        x -= w
    elif anchor in ("midtop", "midbottom", "center"):
        x -= w / 2
    if anchor in ("bottomleft", "bottomright", "midbottom"):
        y -= h
    elif anchor in ("midleft", "midright", "center"):
        y -= h / 2
    return x, y


class Frozen:
    """A blurred, darkened still of a frame, from :meth:`Canvas.freeze`. Only the canvas
    that made it can draw it."""

    def __init__(self, owner: Canvas) -> None:
        self.owner = owner


class Canvas(ABC):
    # ---- geometry ------------------------------------------------------------------------

    @property
    def scale(self) -> float:
        """Device pixels per logical pixel: 1 in software, 2 on Retina with the GPU."""
        return 1.0

    @abstractmethod
    def get_size(self) -> tuple[int, int]: ...

    def get_width(self) -> int:
        return self.get_size()[0]

    def get_height(self) -> int:
        return self.get_size()[1]

    def get_rect(self) -> pygame.Rect:
        return pygame.Rect((0, 0), self.get_size())

    # ---- shapes --------------------------------------------------------------------------

    @abstractmethod
    def circle(
        self,
        center: Point,
        radius: float,
        color: AnyColor,
        *,
        outline: AnyColor | None = None,
        outline_width: int = 1,
    ) -> None:
        """Filled circle with an optional outline ring of ``outline_width`` px."""

    @abstractmethod
    def ring(self, center: Point, radius: float, color: AnyColor) -> None:
        """A 1 px circle outline."""

    @abstractmethod
    def polygon(self, points: Sequence[Point], color: AnyColor) -> None:
        """Filled simple polygon (convex or not)."""

    @abstractmethod
    def pattern(
        self,
        points: Sequence[Point],
        texture: pygame.Surface,
        color: AnyColor,
        *,
        origin: Point,
        tile: float,
    ) -> None:
        """Filled polygon, ``color`` modulated by a repeating grey detail ``texture``.

        Each texel scales the colour by ``2 * grey / 255`` (so 128 leaves it unchanged);
        one repeat spans ``tile`` logical pixels and has a corner at ``origin``, which lets
        the detail stay fixed to the world as it scrolls. The software canvas draws the
        plain colour: detail textures are a GPU feature (ADR 0008).
        """

    @abstractmethod
    def line(
        self, a: Point, b: Point, width: float, color: AnyColor, *, round_caps: bool = True
    ) -> None:
        """Thick line, optionally with round caps."""

    @abstractmethod
    def polyline(self, points: Sequence[Point], width: float, color: AnyColor) -> None: ...

    def dashed_line(
        self,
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
            self.line(
                (a[0] + ux * t, a[1] + uy * t),
                (a[0] + ux * end, a[1] + uy * end),
                width,
                color,
            )
            t = end + gap

    @abstractmethod
    def hairline(self, a: Point, b: Point, color: AnyColor, width: int = 1) -> None:
        """A thin, unrounded line for rules and grid lines."""

    @abstractmethod
    def ellipse(self, rect: RectLike, color: AnyColor) -> None: ...

    @abstractmethod
    def fill_rect(self, rect: RectLike, color: AnyColor) -> None:
        """Axis-aligned rectangle; a translucent colour blends over what is below."""

    @abstractmethod
    def rect_outline(
        self, rect: RectLike, color: AnyColor, width: int = 1, radius: int = 0
    ) -> None: ...

    # ---- decoration -----------------------------------------------------------------------

    @abstractmethod
    def rounded_rect(
        self,
        rect: RectLike,
        fill: AnyColor,
        radius: int = 8,
        *,
        border: AnyColor | None = None,
        border_width: int = 1,
    ) -> None: ...

    @abstractmethod
    def drop_shadow(
        self,
        rect: RectLike,
        radius: int = 8,
        *,
        blur: int = 12,
        offset: tuple[int, int] = (0, 4),
        alpha: int = 110,
    ) -> None:
        """Soft shadow under a rounded rect."""

    @abstractmethod
    def vertical_gradient(
        self, rect: pygame.Rect, stops: tuple[tuple[float, theme.Color], ...]
    ) -> None: ...

    @abstractmethod
    def glow(self, center: Point, radius: int, color: theme.Color, alpha: int) -> None:
        """Soft round glow fading out at ``radius``."""

    @abstractmethod
    def vignette(self, strength: int = 70) -> None:
        """Darken the corners of the whole canvas."""

    # ---- images and text -----------------------------------------------------------------

    @abstractmethod
    def image(
        self,
        image: pygame.Surface,
        pos: Point,
        *,
        anchor: Anchor = "topleft",
        size: tuple[float, float] | None = None,
        alpha: int | None = None,
        tint: theme.Color | None = None,
    ) -> None:
        """Draw ``image`` (stretched to ``size`` logical px if given) with ``anchor`` at
        ``pos``. ``alpha`` overrides the surface's own alpha; ``tint`` multiplies its colour."""

    @abstractmethod
    def text(
        self,
        font: pygame.font.Font,
        text: str,
        pos: Point,
        color: theme.Color,
        *,
        anchor: Anchor = "topleft",
    ) -> pygame.Rect:
        """Draw ``text``; returns its rect in logical px."""

    # ---- state ---------------------------------------------------------------------------

    @abstractmethod
    def shade_sphere(
        self, center: Point, radius: float, *, gloss: float = 0.5, strength: float = 1.0
    ) -> None:
        """Light the round thing already drawn at ``center`` as a sphere in the sun (upper
        right): its far side darkens and a specular highlight appears; ``gloss`` 0 (matte)
        to 1 (polished). A GPU effect; the software canvas skips it."""

    @abstractmethod
    def shade_tube(
        self,
        a: Point,
        b: Point,
        width: float,
        *,
        gloss: float = 0.5,
        strength: float = 1.0,
        round_caps: bool = True,
    ) -> None:
        """Light the bar already drawn from ``a`` to ``b`` as a round tube in the sun, like
        :meth:`shade_sphere`. A GPU effect; the software canvas skips it."""

    @abstractmethod
    def post_process(self, sun: Point) -> None:
        """Finish the world drawn so far like a camera would see it: bloom around bright
        areas, light shafts from ``sun`` and a gentle colour grade. Call it once a frame on
        the main canvas, before the HUD. A GPU effect; the software canvas skips it."""

    @abstractmethod
    def set_clip(self, rect: pygame.Rect | None) -> None: ...

    @abstractmethod
    def group(self, alpha: int, rect: pygame.Rect | None = None) -> AbstractContextManager[Canvas]:
        """Draw into a layer, then composite it at ``alpha``.

        With ``rect`` the layer covers only that rect and its coordinates are local to it.
        """

    @abstractmethod
    def freeze(self, blur: int, shade: theme.RGBA) -> Frozen:
        """A blurred copy of everything drawn so far, darkened by ``shade``."""

    @abstractmethod
    def draw_frozen(self, frozen: Frozen) -> None: ...


_TINTED: weakref.WeakKeyDictionary[pygame.Surface, dict[theme.Color, pygame.Surface]] = (
    weakref.WeakKeyDictionary()
)


def _tinted(image: pygame.Surface, tint: theme.Color) -> pygame.Surface:
    """``image`` with its colour multiplied by ``tint``, cached per image and tint."""
    tints = _TINTED.setdefault(image, {})
    found = tints.get(tint)
    if found is None:
        found = image.copy()
        found.fill((*tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
        if len(tints) > 64:
            tints.clear()
        tints[tint] = found
    return found


class _FrozenSurface(Frozen):
    def __init__(self, owner: Canvas, image: pygame.Surface) -> None:
        super().__init__(owner)
        self.image = image


class SurfaceCanvas(Canvas):
    """Software rendering with pygame into ``surface``."""

    def __init__(self, surface: pygame.Surface) -> None:
        self.surface = surface

    def get_size(self) -> tuple[int, int]:
        return self.surface.get_size()

    def circle(
        self,
        center: Point,
        radius: float,
        color: AnyColor,
        *,
        outline: AnyColor | None = None,
        outline_width: int = 1,
    ) -> None:
        prims.circle(
            self.surface, center, radius, color, outline=outline, outline_width=outline_width
        )

    def ring(self, center: Point, radius: float, color: AnyColor) -> None:
        prims.ring(self.surface, center, radius, color)

    def polygon(self, points: Sequence[Point], color: AnyColor) -> None:
        prims.polygon(self.surface, points, color)

    def pattern(
        self,
        points: Sequence[Point],
        texture: pygame.Surface,
        color: AnyColor,
        *,
        origin: Point,
        tile: float,
    ) -> None:
        prims.polygon(self.surface, points, color)

    def line(
        self, a: Point, b: Point, width: float, color: AnyColor, *, round_caps: bool = True
    ) -> None:
        prims.line(self.surface, a, b, width, color, round_caps=round_caps)

    def polyline(self, points: Sequence[Point], width: float, color: AnyColor) -> None:
        prims.polyline(self.surface, points, width, color)

    def hairline(self, a: Point, b: Point, color: AnyColor, width: int = 1) -> None:
        pygame.draw.line(self.surface, color, a, b, width)

    def ellipse(self, rect: RectLike, color: AnyColor) -> None:
        pygame.draw.ellipse(self.surface, color, as_rect(rect))

    def fill_rect(self, rect: RectLike, color: AnyColor) -> None:
        rect = as_rect(rect)
        if len(color) == 4 and color[3] < 255:
            layer = pygame.Surface(rect.size, pygame.SRCALPHA)
            layer.fill(color)
            self.surface.blit(layer, rect.topleft)
        else:
            pygame.draw.rect(self.surface, color, rect)

    def rect_outline(
        self, rect: RectLike, color: AnyColor, width: int = 1, radius: int = 0
    ) -> None:
        pygame.draw.rect(self.surface, color, as_rect(rect), width, border_radius=radius)

    def rounded_rect(
        self,
        rect: RectLike,
        fill: AnyColor,
        radius: int = 8,
        *,
        border: AnyColor | None = None,
        border_width: int = 1,
    ) -> None:
        prims.rounded_rect(
            self.surface, as_rect(rect), fill, radius, border=border, border_width=border_width
        )

    def drop_shadow(
        self,
        rect: RectLike,
        radius: int = 8,
        *,
        blur: int = 12,
        offset: tuple[int, int] = (0, 4),
        alpha: int = 110,
    ) -> None:
        prims.drop_shadow(
            self.surface, as_rect(rect), radius, blur=blur, offset=offset, alpha=alpha
        )

    def vertical_gradient(
        self, rect: pygame.Rect, stops: tuple[tuple[float, theme.Color], ...]
    ) -> None:
        self.surface.blit(prims.vertical_gradient(rect.size, stops), rect.topleft)

    def glow(self, center: Point, radius: int, color: theme.Color, alpha: int) -> None:
        image = prims.radial_glow(radius, color, alpha)
        self.surface.blit(image, image.get_rect(center=(round(center[0]), round(center[1]))))

    def vignette(self, strength: int = 70) -> None:
        self.surface.blit(prims.vignette(self.surface.get_size(), strength), (0, 0))

    def image(
        self,
        image: pygame.Surface,
        pos: Point,
        *,
        anchor: Anchor = "topleft",
        size: tuple[float, float] | None = None,
        alpha: int | None = None,
        tint: theme.Color | None = None,
    ) -> None:
        if tint is not None:
            image = _tinted(image, tint)
        if size is not None and (round(size[0]), round(size[1])) != image.get_size():
            image = pygame.transform.smoothscale(image, (round(size[0]), round(size[1])))
        if alpha is not None:
            image.set_alpha(alpha)
        rect = image.get_rect()
        setattr(rect, anchor, (round(pos[0]), round(pos[1])))
        self.surface.blit(image, rect)

    def text(
        self,
        font: pygame.font.Font,
        text: str,
        pos: Point,
        color: theme.Color,
        *,
        anchor: Anchor = "topleft",
    ) -> pygame.Rect:
        image = font.render(text, True, color)
        rect = image.get_rect()
        setattr(rect, anchor, (round(pos[0]), round(pos[1])))
        self.surface.blit(image, rect)
        return rect

    def shade_sphere(
        self, center: Point, radius: float, *, gloss: float = 0.5, strength: float = 1.0
    ) -> None:
        """Software parts keep their painted highlights only."""

    def shade_tube(
        self,
        a: Point,
        b: Point,
        width: float,
        *,
        gloss: float = 0.5,
        strength: float = 1.0,
        round_caps: bool = True,
    ) -> None:
        """Software parts keep their painted highlights only."""

    def post_process(self, sun: Point) -> None:
        """Software frames are left as drawn."""

    def set_clip(self, rect: pygame.Rect | None) -> None:
        self.surface.set_clip(rect)

    @contextmanager
    def _group(self, alpha: int, rect: pygame.Rect | None) -> Iterator[Canvas]:
        area = rect if rect is not None else self.surface.get_rect()
        layer = pygame.Surface(area.size, pygame.SRCALPHA)
        yield SurfaceCanvas(layer)
        layer.set_alpha(alpha)
        self.surface.blit(layer, area.topleft)

    def group(self, alpha: int, rect: pygame.Rect | None = None) -> AbstractContextManager[Canvas]:
        return self._group(alpha, rect)

    def freeze(self, blur: int, shade: theme.RGBA) -> Frozen:
        image = prims.blurred_copy(self.surface, blur)
        layer = pygame.Surface(image.get_size(), pygame.SRCALPHA)
        layer.fill(shade)
        image.blit(layer, (0, 0))
        return _FrozenSurface(self, image)

    def draw_frozen(self, frozen: Frozen) -> None:
        assert isinstance(frozen, _FrozenSurface), "frozen by another canvas"
        self.surface.blit(frozen.image, (0, 0))
