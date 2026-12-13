"""World (metres, y-up) <-> screen (pixels, y-down) transform. Pure Python: no pygame."""

from __future__ import annotations

import math


class Camera:
    def __init__(
        self,
        viewport: tuple[int, int, int, int],
        pixels_per_metre: float,
        center: tuple[float, float] = (0.0, 0.0),
        zoom_limits: tuple[float, float] = (15.0, 240.0),
    ) -> None:
        """``viewport`` is (left, top, width, height) in screen pixels."""
        self.viewport = viewport
        self.ppm = pixels_per_metre
        self.cx, self.cy = center
        self.zoom_limits = zoom_limits

    @property
    def _origin(self) -> tuple[float, float]:
        left, top, width, height = self.viewport
        return left + width / 2, top + height / 2

    def world_to_screen(self, x: float, y: float) -> tuple[float, float]:
        ox, oy = self._origin
        return ox + (x - self.cx) * self.ppm, oy - (y - self.cy) * self.ppm

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        ox, oy = self._origin
        return self.cx + (sx - ox) / self.ppm, self.cy - (sy - oy) / self.ppm

    def scale(self, metres: float) -> float:
        return metres * self.ppm

    def visible_x_range(self, margin_m: float = 1.0) -> tuple[float, float]:
        half = self.viewport[2] / 2 / self.ppm
        return self.cx - half - margin_m, self.cx + half + margin_m

    def visible_y_range(self, margin_m: float = 1.0) -> tuple[float, float]:
        half = self.viewport[3] / 2 / self.ppm
        return self.cy - half - margin_m, self.cy + half + margin_m

    def follow(self, target: tuple[float, float], dt: float, stiffness: float = 5.0) -> None:
        """Exponential smoothing toward ``target``; frame-rate independent."""
        k = 1.0 - math.exp(-stiffness * dt)
        self.cx += (target[0] - self.cx) * k
        self.cy += (target[1] - self.cy) * k

    def zoom(self, factor: float, anchor: tuple[float, float] | None = None) -> None:
        """Zoom by ``factor``, keeping the world point under the ``anchor`` pixel fixed."""
        lo, hi = self.zoom_limits
        new_ppm = max(lo, min(hi, self.ppm * factor))
        if anchor is None:
            self.ppm = new_ppm
            return
        wx, wy = self.screen_to_world(*anchor)
        self.ppm = new_ppm
        nx, ny = self.screen_to_world(*anchor)
        self.cx += wx - nx
        self.cy += wy - ny
