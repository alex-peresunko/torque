"""Frame pacing, finding pygame's SDL library, and choosing the renderer."""

import pygame
import pytest

from torque.config import DisplayConfig
from torque.game.display import (
    FramePacer,
    SoftwareDisplay,
    is_sdl_library,
    open_display,
)


def test_vsync_jitter_is_smoothed_to_the_refresh_period() -> None:
    pace = FramePacer()
    period = 1 / 120
    jittered = [period + (0.0004 if i % 2 else -0.0004) for i in range(20)]
    paced = [pace(dt) for dt in jittered]
    steady = paced[10:]
    assert all(dt == pytest.approx(period, abs=1e-4) for dt in steady)
    assert max(steady) - min(steady) < 0.1 * (max(jittered) - min(jittered))


def test_a_real_hitch_is_not_hidden() -> None:
    pace = FramePacer()
    for _ in range(20):
        pace(1 / 120)
    assert pace(0.05) == 0.05


@pytest.mark.parametrize(
    ("name", "core"),
    [
        ("SDL2.dll", True),  # Windows wheel, in pygame/
        ("libSDL2-2.0.0.dylib", True),  # macOS wheel, in pygame/.dylibs
        ("libSDL2-2-50d19f93.0.so.0.3200.10", True),  # Linux wheel, in pygame_ce.libs
        ("SDL2_mixer.dll", False),
        ("libSDL2_ttf-2.0.0.2400.0.dylib", False),
        ("libSDL2_image-2-d6906c81.0.so.0.800.12", False),
        ("sdl2.cp314-win_amd64.pyd", False),
    ],
)
def test_finds_only_the_core_sdl_library(name: str, core: bool) -> None:
    assert is_sdl_library(name) is core


def test_dummy_video_uses_the_software_display(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    try:
        display = open_display(DisplayConfig(), software=False)
        assert isinstance(display, SoftwareDisplay)
        assert display.size == (1280, 720)
        assert display.canvas.scale == 1.0
    finally:
        pygame.quit()
