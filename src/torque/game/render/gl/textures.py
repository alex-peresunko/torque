"""GPU textures for pygame surfaces and text.

Small images and text share one atlas texture, packed in shelves, so most of a frame draws
with a single texture bound. Large images (the sky, full-width haze bands, panel shadows)
get a texture of their own. Pixels are stored premultiplied by alpha, which keeps edges
clean when sprites are scaled or drawn between pixels.

Surfaces are tracked weakly: when one is garbage-collected its texture is released, and
its atlas space is reclaimed the next time the atlas is rebuilt.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from dataclasses import dataclass

import moderngl
import pygame

ATLAS_SIZE = 2048
MAX_ATLAS_ITEM = 256
"""Images larger than this on either side get their own texture."""
_PAD = 2
_WHITE = 4
"""Side of the opaque white block at the atlas origin, sampled by untextured shapes."""


@dataclass(frozen=True, slots=True)
class Region:
    """Where an image lives on the GPU: its texture and its corners in texture coordinates.
    ``(u0, v0)`` is the image's top-left."""

    texture: moderngl.Texture
    u0: float
    v0: float
    u1: float
    v1: float


PATTERN_SIZE = 512
PATTERN_LAYERS = 8
"""Detail textures (Canvas.pattern) share one array texture, so they never break a batch."""


def premultiplied(surface: pygame.Surface) -> bytes:
    """RGBA bytes of ``surface``, top row first, with colour multiplied by alpha."""
    if not surface.get_flags() & pygame.SRCALPHA:
        surface = _with_alpha(surface)
    return pygame.image.tobytes(surface.premul_alpha(), "RGBA")


def _with_alpha(surface: pygame.Surface) -> pygame.Surface:
    copy = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    copy.blit(surface, (0, 0))
    return copy


class Atlas:
    """One RGBA texture filled with images in rows ("shelves")."""

    def __init__(self, ctx: moderngl.Context, size: int = ATLAS_SIZE) -> None:
        self.size = size
        self.texture = ctx.texture((size, size), 4)
        self.texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.generation = 0
        self.clear()
        half = _WHITE / 2 / size
        self.white = (half, half)
        """Texture coordinates of a white texel."""

    def clear(self) -> None:
        """Forget every image; the white block stays.

        The whole texture is zeroed: filtering samples the padding around each image, which
        must be transparent rather than whatever was there before."""
        self.generation += 1
        self._x = _WHITE + _PAD
        self._y = 0
        self._row = _WHITE + _PAD
        self.texture.write(bytes(self.size * self.size * 4))
        self.texture.write(b"\xff" * (_WHITE * _WHITE * 4), viewport=(0, 0, _WHITE, _WHITE))

    def add(self, data: bytes, width: int, height: int) -> tuple[float, float, float, float] | None:
        """Pack a ``width`` x ``height`` image; returns its (u0, v0, u1, v1) or None if full."""
        if self._x + width + _PAD > self.size:
            self._x = 0
            self._y += self._row
            self._row = 0
        if self._y + height + _PAD > self.size:
            return None
        x, y = self._x, self._y
        self.texture.write(data, viewport=(x, y, width, height))
        self._x += width + _PAD
        self._row = max(self._row, height + _PAD)
        s = self.size
        return (x / s, y / s, (x + width) / s, (y + height) / s)


class TextureStore:
    """Finds or uploads the GPU copy of surfaces and of rendered text."""

    def __init__(self, ctx: moderngl.Context, before_reset: Callable[[], None]) -> None:
        self.ctx = ctx
        self.atlas = Atlas(ctx)
        self._before_reset = before_reset
        self._images: weakref.WeakKeyDictionary[pygame.Surface, Region] = (
            weakref.WeakKeyDictionary()
        )
        self._own: weakref.WeakKeyDictionary[pygame.Surface, moderngl.Texture] = (
            weakref.WeakKeyDictionary()
        )
        self.patterns = ctx.texture_array((PATTERN_SIZE, PATTERN_SIZE, PATTERN_LAYERS), 4)
        self.patterns.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        self.patterns.repeat_x = self.patterns.repeat_y = True
        self.patterns.anisotropy = 8.0
        self.patterns.build_mipmaps()  # complete (if empty) from the start
        # detail textures live as long as the canvas (a handful, built once)
        self._pattern_layers: dict[pygame.Surface, int] = {}
        self._texts: dict[tuple[int, str], tuple[Region, int, int]] = {}
        self._layouts: dict[tuple[int, str], list[int]] = {}
        self._released: list[moderngl.Texture] = []

    @property
    def white(self) -> tuple[float, float]:
        return self.atlas.white

    def image(self, surface: pygame.Surface) -> Region:
        region = self._images.get(surface)
        if region is not None:
            return region
        w, h = surface.get_size()
        data = premultiplied(surface)
        if w > MAX_ATLAS_ITEM or h > MAX_ATLAS_ITEM:
            texture = self.ctx.texture((w, h), 4, data)
            texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
            texture.repeat_x = texture.repeat_y = False
            self._own[surface] = texture
            weakref.finalize(surface, self._released.append, texture)
            region = Region(texture, 0.0, 0.0, 1.0, 1.0)
        else:
            region = Region(self.atlas.texture, *self._pack(data, w, h))
        self._images[surface] = region
        return region

    def pattern(self, surface: pygame.Surface) -> int:
        """Layer of :attr:`patterns` holding the opaque detail ``surface``, uploaded once."""
        layer = self._pattern_layers.get(surface)
        if layer is not None:
            return layer
        square = surface
        if square.get_size() != (PATTERN_SIZE, PATTERN_SIZE):
            square = pygame.transform.smoothscale(surface, (PATTERN_SIZE, PATTERN_SIZE))
        layer = len(self._pattern_layers)
        assert layer < PATTERN_LAYERS, "too many detail textures"
        data = pygame.image.tobytes(square, "RGBA")
        self.patterns.write(data, viewport=(0, 0, layer, PATTERN_SIZE, PATTERN_SIZE, 1))
        self.patterns.build_mipmaps()
        self._pattern_layers[surface] = layer
        return layer

    def glyph(self, font: pygame.font.Font, char: str) -> tuple[Region, int, int]:
        """One character rendered white in ``font`` (tinted when drawn), with its size.

        Text is drawn glyph by glyph so that changing numbers (distance, time) never upload
        anything once their digits have been seen: uploading mid-frame stalls the GPU."""
        key = (id(font), char)
        found = self._texts.get(key)
        if found is not None:
            return found
        image = font.render(char, True, (255, 255, 255))
        w, h = image.get_size()
        region = Region(self.atlas.texture, *self._pack(premultiplied(image), w, h))
        entry = (region, w, h)
        self._texts[key] = entry
        return entry

    def layout(self, font: pygame.font.Font, text: str) -> list[int]:
        """Left edge of every character of ``text``, in px, kerning included."""
        key = (id(font), text)
        found = self._layouts.get(key)
        if found is not None:
            return found
        if len(self._layouts) > 4096:
            self._layouts.clear()
        edges = [font.size(text[:i])[0] for i in range(len(text))]
        self._layouts[key] = edges
        return edges

    def release_unused(self) -> None:
        """Free the textures of surfaces that no longer exist; call between frames."""
        for texture in self._released:
            texture.release()
        self._released.clear()

    def _pack(self, data: bytes, w: int, h: int) -> tuple[float, float, float, float]:
        uv = self.atlas.add(data, w, h)
        if uv is None:
            # full: draw what is queued, then start the atlas over
            self._before_reset()
            self.atlas.clear()
            self._images = weakref.WeakKeyDictionary(
                {s: r for s, r in self._images.items() if r.texture is not self.atlas.texture}
            )
            self._texts.clear()
            uv = self.atlas.add(data, w, h)
            assert uv is not None, "every atlas item fits in an empty atlas"
        return uv
