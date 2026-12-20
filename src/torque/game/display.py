"""The window and what the scenes draw on each frame (ADR 0008).

``GLDisplay`` opens an OpenGL 3.3 window at the screen's full resolution with vsync and
draws through :class:`GLCanvas`. ``SoftwareDisplay`` is the classic pygame window drawn by
:class:`SurfaceCanvas`; it is used with ``--software``, in tests (``SDL_VIDEODRIVER=dummy``)
and whenever OpenGL cannot be set up.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import statistics
import time
from abc import ABC, abstractmethod
from collections import deque
from pathlib import Path

import pygame

from torque.config import DisplayConfig
from torque.game.render.canvas import Canvas, SurfaceCanvas
from torque.game.ui.window_icon import make_window_icon

log = logging.getLogger(__name__)

_WINDOWS_HIGH_DPI = {
    # let SDL report window sizes in points and give OpenGL every physical pixel,
    # as macOS does by itself
    "SDL_WINDOWS_DPI_AWARENESS": "permonitorv2",
    "SDL_WINDOWS_DPI_SCALING": "1",
}


class FramePacer:
    """Steady frame times from a vsynced loop.

    Timer readings jitter around the display's refresh period. Feeding them to the
    simulation makes it take 1 step one frame and 2 the next. A reading within a fifth of
    the recent median is taken to be exactly one refresh; anything else (a hitch, a move to
    a display with another refresh rate) passes through unchanged.
    """

    def __init__(self, window: int = 31) -> None:
        self._recent: deque[float] = deque(maxlen=window)

    def __call__(self, dt: float) -> float:
        self._recent.append(dt)
        if len(self._recent) < 5:
            return dt
        middle = statistics.median(self._recent)
        # the mean of the readings near the median: steady even when timing alternates
        near = [x for x in self._recent if abs(x - middle) < 0.2 * middle]
        if not near:
            return dt
        period = statistics.fmean(near)
        return period if abs(dt - period) < 0.2 * period else dt


class Display(ABC):
    def __init__(self, config: DisplayConfig) -> None:
        self.config = config
        self.clock = pygame.time.Clock()
        self._last = time.perf_counter()

    def _elapsed(self) -> float:
        """Seconds since the previous frame, measured precisely (the pygame clock only
        counts whole milliseconds: 8 ms instead of 8.33 would run the game 4% fast)."""
        now = time.perf_counter()
        elapsed, self._last = now - self._last, now
        return elapsed

    def restart_timing(self) -> None:
        """Forget the time spent so far this frame: the next tick counts from now."""
        self.clock.tick()
        self._last = time.perf_counter()

    @property
    @abstractmethod
    def canvas(self) -> Canvas: ...

    @property
    @abstractmethod
    def size(self) -> tuple[int, int]:
        """Logical size of the window."""

    @abstractmethod
    def tick(self) -> float:
        """Wait as needed for the next frame; returns the time since the last one."""

    @abstractmethod
    def begin_frame(self) -> None:
        """Called before the scene draws."""

    @abstractmethod
    def present(self) -> None:
        """Show what was drawn this frame."""

    @abstractmethod
    def handle_resize(self) -> tuple[int, int]:
        """The window changed size; returns the new logical size."""

    def is_resize(self, event: pygame.event.Event) -> bool:
        return event.type == pygame.VIDEORESIZE


class SoftwareDisplay(Display):
    def __init__(self, config: DisplayConfig) -> None:
        super().__init__(config)
        flags = pygame.RESIZABLE if config.resizable else 0
        pygame.display.set_icon(make_window_icon())  # before the window, for Windows' taskbar
        self.screen = pygame.display.set_mode((config.width, config.height), flags)
        self._canvas = SurfaceCanvas(self.screen)

    @property
    def canvas(self) -> Canvas:
        if self._canvas.surface is not self.screen:
            self._canvas = SurfaceCanvas(self.screen)
        return self._canvas

    @property
    def size(self) -> tuple[int, int]:
        return self.screen.get_size()

    def tick(self) -> float:
        self.clock.tick(self.config.fps)
        return self._elapsed()

    def begin_frame(self) -> None:
        """Nothing to prepare: the scenes paint over the whole window."""

    def present(self) -> None:
        pygame.display.flip()

    def handle_resize(self) -> tuple[int, int]:
        """Pick up the new display surface; windows below the minimum snap back up to it."""
        surface = pygame.display.get_surface()
        assert surface is not None, "the display is open"
        w, h = surface.get_size()
        size = (max(w, self.config.min_width), max(h, self.config.min_height))
        if size != (w, h):
            surface = pygame.display.set_mode(size, pygame.RESIZABLE)
        self.screen = surface
        return size


class GLDisplay(Display):
    """An OpenGL window drawn at its full pixel resolution, paced by vsync."""

    def __init__(self, config: DisplayConfig) -> None:
        super().__init__(config)
        import moderngl  # noqa: PLC0415 - only when the GPU path is used

        from torque.game.render.gl.canvas import GLCanvas  # noqa: PLC0415

        for attr, value in (
            (pygame.GL_CONTEXT_MAJOR_VERSION, 3),
            (pygame.GL_CONTEXT_MINOR_VERSION, 3),
            (pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE),
            (pygame.GL_CONTEXT_FORWARD_COMPATIBLE_FLAG, 1),
            (pygame.GL_DOUBLEBUFFER, 1),
        ):
            pygame.display.gl_set_attribute(attr, value)
        self.window = pygame.Window(
            config.title,
            (config.width, config.height),
            opengl=True,
            allow_high_dpi=True,
            resizable=config.resizable,
        )
        self.window.minimum_size = (config.min_width, config.min_height)
        self.window.set_icon(make_window_icon())
        self.ctx = moderngl.create_context(require=330)
        self._sdl = _bundled_sdl()
        self.vsync = self._enable_vsync()
        self.pacer = FramePacer()
        self._canvas = GLCanvas(self.ctx, self.size, self._pixel_scale())
        pygame.key.start_text_input()
        log.info("OpenGL %s, vsync %s", self.ctx.info["GL_RENDERER"], self.vsync)

    @property
    def canvas(self) -> Canvas:
        return self._canvas

    @property
    def size(self) -> tuple[int, int]:
        w, h = self.window.size
        return (w, h)

    def tick(self) -> float:
        if self.vsync:
            # hold to ~fps; the buffer swap then lands on the next refresh
            self.clock.tick(self.config.fps)
            return self.pacer(self._elapsed())
        self.clock.tick(self.config.fps)
        return self._elapsed()

    def begin_frame(self) -> None:
        self._canvas.begin_frame()

    def present(self) -> None:
        self._canvas.present_to_screen(self.ctx.screen, self._drawable_size())
        self.window.flip()

    def handle_resize(self) -> tuple[int, int]:
        self._canvas.resize(self.size, self._pixel_scale())
        return self.size

    def is_resize(self, event: pygame.event.Event) -> bool:
        if event.type in (pygame.WINDOWRESIZED, pygame.WINDOWSIZECHANGED):
            return True
        # moved onto a screen with another pixel density
        return event.type == pygame.WINDOWMOVED and self._pixel_scale() != self._canvas.scale

    def _pixel_scale(self) -> float:
        """Physical pixels per logical pixel (2 on Retina, 1.5 at 150% on Windows...)."""
        w, _ = self.size
        return max(1.0, self._drawable_size()[0] / max(1, w))

    def _drawable_size(self) -> tuple[int, int]:
        if self._sdl is not None:
            window = self._sdl.SDL_GL_GetCurrentWindow()
            w, h = ctypes.c_int(), ctypes.c_int()
            self._sdl.SDL_GL_GetDrawableSize(window, ctypes.byref(w), ctypes.byref(h))
            if w.value > 0 and h.value > 0:
                return (w.value, h.value)
        return self.size

    def _enable_vsync(self) -> bool:
        if self._sdl is None or self._sdl.SDL_GL_SetSwapInterval(1) != 0:
            return False
        return bool(self._sdl.SDL_GL_GetSwapInterval() != 0)


_SDL_NAME = re.compile(r"^(lib)?SDL2([-.])")


def is_sdl_library(name: str) -> bool:
    """True for pygame's bundled core SDL2 library, not SDL2_image, SDL2_mixer..."""
    return bool(_SDL_NAME.match(name)) and (name.endswith((".dll", ".dylib")) or ".so" in name)


def _bundled_sdl() -> ctypes.CDLL | None:
    """The SDL library pygame itself loaded, to call what pygame does not expose.

    It must be the very same copy: another SDL would have its own, empty state. pygame-ce
    wheels keep it in ``pygame/`` (Windows), ``pygame/.dylibs`` (macOS) or
    ``pygame_ce.libs`` (Linux).
    """
    package = Path(pygame.__file__).parent
    folders = [package, package / ".dylibs", package.parent / "pygame_ce.libs"]
    for folder in folders:
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir()):
            if is_sdl_library(entry.name):
                try:
                    lib = ctypes.CDLL(str(entry))
                except OSError:
                    continue
                lib.SDL_GL_GetCurrentWindow.restype = ctypes.c_void_p
                lib.SDL_GL_GetDrawableSize.argtypes = [
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_int),
                ]
                lib.SDL_GL_SetSwapInterval.argtypes = [ctypes.c_int]
                return lib
    log.warning("pygame's SDL library not found: no vsync, frames paced by a timer")
    return None


def open_display(config: DisplayConfig, *, software: bool) -> Display:
    """The GPU window unless ``software`` is asked for or OpenGL 3.3 is unavailable."""
    if software or os.environ.get("SDL_VIDEODRIVER") == "dummy":
        pygame.display.init()
        return SoftwareDisplay(config)
    saved = {k: os.environ.get(k) for k in _WINDOWS_HIGH_DPI}
    os.environ.update(_WINDOWS_HIGH_DPI)
    pygame.display.init()
    try:
        return GLDisplay(config)
    except Exception as exc:  # any driver or context failure: fall back, never crash
        log.warning("OpenGL unavailable (%s): using software rendering", exc)
    # the DPI hints only suit OpenGL: restart the video system without them
    pygame.display.quit()
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    pygame.display.init()
    return SoftwareDisplay(config)
