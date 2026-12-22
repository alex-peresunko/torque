"""The GPU canvas, drawn offscreen. Skipped where OpenGL 3.3 is not available (CI runners)."""

from collections.abc import Iterator
from dataclasses import replace

import numpy as np
import pygame
import pytest

from torque.game.render import textures
from torque.game.render.canvas import Lamp, SurfaceCanvas
from torque.game.render.moods import MOODS, Mood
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


def _region(c: GLCanvas, rect: pygame.Rect) -> np.ndarray:
    k = int(c.scale)
    image = c.read_pixels().subsurface(pygame.Rect(rect.x * k, rect.y * k, rect.w * k, rect.h * k))
    return np.frombuffer(pygame.image.tobytes(image, "RGB"), np.uint8).reshape(-1, 3)


def test_a_detail_texture_varies_the_colour_around_itself(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    box = [(20.0, 20.0), (180.0, 20.0), (180.0, 100.0), (20.0, 100.0)]
    canvas.pattern(box, textures.soil(), (120, 90, 60), origin=(0, 0), tile=60)
    inside = _region(canvas, pygame.Rect(30, 30, 140, 60))
    mean = inside.mean(axis=0)
    assert all(abs(m - c) < 8 for m, c in zip(mean, (120, 90, 60), strict=True))
    assert inside[:, 0].std() > 4  # detail, not a flat fill
    assert _px(canvas, 10, 10) == (0, 0, 0)  # nothing outside the shape


def test_a_detail_texture_moves_with_its_origin(canvas: GLCanvas) -> None:
    box = [(0.0, 0.0), (200.0, 0.0), (200.0, 120.0), (0.0, 120.0)]
    canvas.pattern(box, textures.rock(), (150, 150, 150), origin=(0, 0), tile=80)
    before = _region(canvas, pygame.Rect(40, 40, 20, 20))
    canvas.pattern(box, textures.rock(), (150, 150, 150), origin=(10, 0), tile=80)
    after = _region(canvas, pygame.Rect(50, 40, 20, 20))
    assert abs(before.astype(int) - after.astype(int)).mean() < 3


def test_post_processing_lights_the_sky_around_the_sun(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (70, 110, 170))
    canvas.fill_rect(pygame.Rect(0, 90, 200, 30), (20, 20, 20))
    canvas.circle((150, 30), 8, (255, 252, 236))
    beside, far = _px(canvas, 150, 46), _px(canvas, 20, 60)
    canvas.post_process((150, 30))
    assert sum(_px(canvas, 150, 46)) > sum(beside) + 15  # glow and shafts
    assert _close(_px(canvas, 20, 60), far, tol=20)  # far from it: only graded
    assert sum(_px(canvas, 100, 110)) < 80  # shadows stay dark


def test_effects_can_be_switched_off(canvas: GLCanvas) -> None:
    canvas.effects = False
    box = [(0.0, 0.0), (200.0, 0.0), (200.0, 120.0), (0.0, 120.0)]
    canvas.pattern(box, textures.soil(), (120, 90, 60), origin=(0, 0), tile=60)
    canvas.post_process((150, 30))
    assert _region(canvas, pygame.Rect(10, 10, 180, 100)).std(axis=0).max() < 1


def test_a_sphere_is_lit_from_the_upper_right(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    canvas.circle((100, 60), 40, (160, 160, 160))
    canvas.shade_sphere((100, 60), 40)
    lit, shaded = sum(_px(canvas, 120, 40)), sum(_px(canvas, 75, 85))
    assert lit > shaded + 120
    assert _px(canvas, 30, 60) == (0, 0, 0)  # nothing outside the disc


def test_a_tube_is_lit_on_its_upper_side(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    canvas.line((20, 60), (180, 60), 30, (160, 160, 160), round_caps=False)
    canvas.shade_tube((20, 60), (180, 60), 30, round_caps=False)
    assert sum(_px(canvas, 100, 50)) > sum(_px(canvas, 100, 71)) + 90
    assert _px(canvas, 100, 90) == (0, 0, 0)


def test_daylight_tints_what_is_drawn_until_it_is_reset(canvas: GLCanvas) -> None:
    canvas.set_light((128, 255, 0))
    canvas.fill_rect(pygame.Rect(0, 0, 100, 120), (200, 200, 200))
    with canvas.unlit():
        canvas.fill_rect(pygame.Rect(100, 0, 50, 120), (200, 200, 200))
    canvas.set_light()
    canvas.fill_rect(pygame.Rect(150, 0, 50, 120), (200, 200, 200))
    assert _close(_px(canvas, 50, 60), (100, 200, 0))
    assert _close(_px(canvas, 125, 60), (200, 200, 200))
    assert _close(_px(canvas, 175, 60), (200, 200, 200))


def test_a_lamp_lights_its_surroundings_and_a_beam_only_its_way(canvas: GLCanvas) -> None:
    canvas.set_light((60, 60, 60), [Lamp((100, 60), 60, (255, 255, 255), 1.0, 0.0, 0.4)])
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (200, 200, 200))
    ahead, behind, far = _px(canvas, 120, 60), _px(canvas, 80, 60), _px(canvas, 195, 60)
    assert ahead[0] > behind[0] + 50
    assert _close(behind, (47, 47, 47)) and _close(far, (47, 47, 47))


def test_a_gradient_strip_blends_between_its_lines(canvas: GLCanvas) -> None:
    top, bottom = [(0.0, 10.0), (200.0, 10.0)], [(0.0, 110.0), (200.0, 110.0)]
    canvas.gradient_strip(top, bottom, (200, 0, 0), (0, 0, 200))
    assert _close(_px(canvas, 100, 60), (100, 0, 100), tol=8)
    assert _px(canvas, 100, 12)[0] > 180 and _px(canvas, 100, 108)[2] > 180


def test_a_mirror_shows_what_is_above_it(canvas: GLCanvas) -> None:
    canvas.fill_rect(pygame.Rect(0, 0, *SIZE), (0, 0, 0))
    canvas.fill_rect(pygame.Rect(80, 40, 40, 20), (250, 0, 0))
    line = [(0.0, 60.0), (200.0, 60.0)]
    floor = [(0.0, 120.0), (200.0, 120.0)]
    canvas.mirror(line, floor, alpha=255, fade=1000.0, ripple=0.0, time=0.0)
    assert _px(canvas, 100, 70)[0] > 200  # the red block, upside down
    assert _close(_px(canvas, 100, 100), (0, 0, 0))  # black above it
    assert _close(_px(canvas, 40, 70), (0, 0, 0))


@pytest.mark.parametrize("mood", MOODS.values())
def test_the_sky_runs_from_zenith_to_horizon(canvas: GLCanvas, mood: Mood) -> None:
    canvas.sky(replace(mood, cover=0.0, stars=0.0, aurora=0.0, glow=0.0), horizon=110.0,
               scroll=0.0, time=0.0)  # fmt: skip
    assert _close(_px(canvas, 4, 1), mood.zenith, tol=40)
    assert _close(_px(canvas, 4, 116), mood.horizon, tol=25)
