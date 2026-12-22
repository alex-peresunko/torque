"""The GPU and software canvases draw the same scenes (the GPU's detail textures and
post-processing switched off). Skipped without OpenGL 3.3."""

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pygame
import pytest

from torque.app import App
from torque.game.render.canvas import SurfaceCanvas
from torque.game.scenes.base import Scene
from torque.game.scenes.build_scene import BuildScene
from torque.game.scenes.run_scene import RunScene

moderngl = pytest.importorskip("moderngl")
from torque.game.render.gl.canvas import GLCanvas  # noqa: E402


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[App]:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    monkeypatch.setattr(pygame.time, "get_ticks", lambda: 1000)  # still flags and gyros
    application = App()
    yield application
    pygame.quit()


@pytest.fixture
def gl() -> Iterator[GLCanvas]:
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception as exc:
        pytest.skip(f"no OpenGL 3.3 context: {exc}")
    yield GLCanvas(ctx, (1280, 720), 2.0, effects=False)
    ctx.release()


def _difference(scene: Scene, gl: GLCanvas) -> float:
    soft = pygame.Surface((1280, 720))
    scene.draw(SurfaceCanvas(soft))
    gl.begin_frame()
    scene.draw(gl)
    hard = pygame.transform.smoothscale(gl.read_pixels(), (1280, 720))
    a = np.frombuffer(pygame.image.tobytes(soft, "RGB"), np.uint8).astype(np.int16)
    b = np.frombuffer(pygame.image.tobytes(hard, "RGB"), np.uint8).astype(np.int16)
    return float(np.abs(a - b).mean())


def test_build_scene_matches(app: App, gl: GLCanvas) -> None:
    app.scene.update(1 / 60)
    # mostly grid lines and deck seams, which software snaps to whole pixels
    assert _difference(app.scene, gl) < 4.5


def test_run_scene_matches_while_racing_and_on_the_results(app: App, gl: GLCanvas) -> None:
    build = app.scene
    assert isinstance(build, BuildScene)
    app.open_run(build.editor.design, 4242)
    for _ in range(240):
        app.scene.update(1 / 60)
    assert _difference(app.scene, gl) < 3.0
    run = app.scene
    assert isinstance(run, RunScene)
    run.session.abort()
    app.scene.update(1 / 60)
    assert _difference(app.scene, gl) < 4.0
