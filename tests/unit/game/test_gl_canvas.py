"""The GPU canvas, drawn offscreen. Skipped where OpenGL 3.3 is not available (CI runners)."""

from collections.abc import Iterator

import pygame
import pytest

from torque.game.render.canvas import SurfaceCanvas
from torque.game.ui import theme

moderngl = pytest.importorskip("moderngl")
from torque.game.render.gl.canvas import GLCanvas  # noqa: E402

SIZE = (200, 120)


@pytest.fixture
def canvas() -> Iterator[GLCanvas]:
    pygame.font.init()
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception as exc:  # no GPU or driver: nothing to test here
        pytest.skip(f"no OpenGL 3.3 context: {exc}")
    glc = GLCanvas(ctx, SIZE, 2.0)
    glc.begin_frame()
    yield glc
    ctx.release()


def _px(c: GLCanvas, x: float, y: float) -> tuple[int, int, int]:
    """Logical pixel (x, y) of what has been drawn so far."""
    image = c.read_pixels()
    k = c.scale
    r, g, b, _ = image.get_at((int(x * k), int(y * k)))
    return (r, g, b)


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tol: int = 6) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b, strict=True))


def test_frame_is_drawn_at_device_resolution(canvas: GLCanvas) -> None:
    assert canvas.get_size() == SIZE
    assert canvas.read_pixels().get_size() == (400, 240)


def test_shapes_fill_their_area_only(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (10, 20, 30))
    canvas.circle((40, 40), 15, (250, 0, 0))
    canvas.line((100, 20), (180, 20), 8, (0, 250, 0))
    canvas.polygon([(100, 60), (180, 60), (140, 110), (140, 80)], (0, 0, 250))
    canvas.rounded_rect(pygame.Rect(10, 70, 60, 40), (240, 240, 0, 255), 10)
    assert _close(_px(canvas, 40, 40), (250, 0, 0))
    assert _close(_px(canvas, 40, 60), (10, 20, 30))  # outside the circle
    assert _close(_px(canvas, 140, 20), (0, 250, 0))
    assert _close(_px(canvas, 140, 26), (10, 20, 30))  # beyond the line's half width
    assert _close(_px(canvas, 120, 64), (0, 0, 250))
    assert _close(_px(canvas, 125, 85), (10, 20, 30))  # inside the concave notch
    assert _close(_px(canvas, 40, 90), (240, 240, 0))
    assert _close(_px(canvas, 11, 71), (10, 20, 30))  # the rounded corner is cut


def test_translucent_layer_blends(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    with canvas.group(128) as layer:
        layer.fill_rect(pygame.Rect(0, 0, 100, 120), (200, 200, 200))
    assert _close(_px(canvas, 50, 50), (100, 100, 100), tol=8)
    assert _close(_px(canvas, 150, 50), (0, 0, 0))


def test_text_has_the_software_layout(canvas: GLCanvas) -> None:
    font = theme.Fonts.load().bold
    soft = SurfaceCanvas(pygame.Surface(SIZE)).text(font, "Torque 42", (100, 60), theme.TEXT)
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    rect = canvas.text(font, "Torque 42", (100, 60), theme.TEXT, anchor="topleft")
    assert rect == soft
    inked = canvas.read_pixels().subsurface(
        pygame.Rect(rect.x * 2, rect.y * 2, rect.width * 2, rect.height * 2)
    )
    assert max(inked.get_at((x, y)).r for x in range(0, inked.get_width(), 2)
               for y in range(inked.get_height())) > 200  # fmt: skip


def test_freeze_blurs_what_was_drawn(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    canvas.fill_rect(pygame.Rect(0, 0, 100, 120), (255, 255, 255))
    frozen = canvas.freeze(5, (0, 0, 0, 0))
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    canvas.draw_frozen(frozen)
    left, edge, right = _px(canvas, 40, 60), _px(canvas, 100, 60), _px(canvas, 160, 60)
    assert left[0] > 230 and right[0] < 25
    assert 40 < edge[0] < 215  # softened across the edge


def test_the_atlas_starts_over_when_full(canvas: GLCanvas) -> None:
    generation = canvas.store.atlas.generation
    sprites = [pygame.Surface((200, 200), pygame.SRCALPHA) for _ in range(120)]
    for i, sprite in enumerate(sprites):
        sprite.fill((i, 255 - i, 128, 255))
        canvas.image(sprite, (0, 0), size=(10, 10))
    assert canvas.store.atlas.generation > generation
    canvas.image(sprites[-1], (50, 50), size=(20, 20))
    assert _close(_px(canvas, 60, 60), (119, 136, 128))
