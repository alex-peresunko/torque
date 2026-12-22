"""An Ice Field's ice sheets: a glassy layer over the ground, with glints and cracks.

Only paint: the ice has no thickness in the physics, just almost no grip.
"""

from __future__ import annotations

import bisect
import math

from torque.game.render.backdrop import hash01
from torque.game.render.camera import Camera
from torque.game.render.canvas import Canvas
from torque.game.ui import theme
from torque.physics.terrain import FeatureKind, TerrainStream

Point = tuple[float, float]

_THICK_M = 0.2
_SHINE_M = 0.75
"""How deep reflections show in the ice."""
_CRACK_CELL_M = 1.6


def draw_ice(
    canvas: Canvas, camera: Camera, terrain: TerrainStream, *, shine: bool = False
) -> None:
    """Every ice sheet in view, laid over the ground's surface; or, with ``shine``, what the
    ice reflects (drawn after the vehicle, so it mirrors it)."""
    x0, x1 = camera.visible_x_range(margin_m=1.0)
    gen = terrain.generator
    if x1 <= gen.config.start_pad_m:
        return
    points = [p for chunk in terrain.chunks for p in chunk.points]
    xs = [x for x, _ in points]
    for zone in gen.plan.zones_between(max(0.0, x0), x1):
        for sheet in zone.features:
            if sheet.kind is not FeatureKind.ICE or sheet.end < x0 or sheet.start > x1:
                continue
            lo, hi = max(x0, sheet.start), min(x1, sheet.end)
            top = _surface(points, xs, lo, hi)
            if len(top) < 2:
                continue
            if shine:
                line = [camera.world_to_screen(x, y) for x, y in top]
                under = [camera.world_to_screen(x, y - _SHINE_M) for x, y in top]
                fade = camera.scale(_SHINE_M * 0.55)
                canvas.mirror(line, under, alpha=205, fade=fade, ripple=0.6, time=0.0)
            else:
                _draw_sheet(canvas, camera, top)


def _surface(points: list[Point], xs: list[float], lo: float, hi: float) -> list[Point]:
    """The ground line from ``lo`` to ``hi``, with exact end points."""
    i = bisect.bisect_right(xs, lo)
    j = bisect.bisect_left(xs, hi)
    inner = points[i:j]
    return [(lo, _y_at(points, xs, lo)), *inner, (hi, _y_at(points, xs, hi))]


def _y_at(points: list[Point], xs: list[float], x: float) -> float:
    i = min(max(bisect.bisect_right(xs, x) - 1, 0), len(points) - 2)
    (xa, ya), (xb, yb) = points[i], points[i + 1]
    return ya + (yb - ya) * ((x - xa) / (xb - xa) if xb != xa else 0.0)


def _draw_sheet(canvas: Canvas, camera: Camera, top: list[Point]) -> None:
    # the sheet thins to nothing at its ends
    def thickness(x: float) -> float:
        return _THICK_M * min(1.0, (x - top[0][0]) / 0.5, (top[-1][0] - x) / 0.5)

    under = [(x, y - thickness(x)) for x, y in top]
    sheet = [camera.world_to_screen(x, y) for x, y in [*top, *reversed(under)]]
    canvas.polygon(sheet, (*theme.ICE, 235))
    # a deeper blue along the bottom, where the ice is thickest
    mid = [(x, y - thickness(x) * 0.55) for x, y in top]
    band = [camera.world_to_screen(x, y) for x, y in [*mid, *reversed(under)]]
    canvas.polygon(band, (*theme.shade(theme.ICE, 0.82), 200))
    line = [camera.world_to_screen(x, y) for x, y in top]
    canvas.polyline(line, max(1.5, camera.scale(0.035)), (250, 254, 255))
    _draw_cracks(canvas, camera, top)


def _draw_cracks(canvas: Canvas, camera: Camera, top: list[Point]) -> None:
    """Thin cracks and bright glints, fixed to the world."""
    width = max(1.0, camera.scale(0.015))
    x0, x1 = top[0][0], top[-1][0]
    xs = [x for x, _ in top]
    for cell in range(math.floor(x0 / _CRACK_CELL_M), math.floor(x1 / _CRACK_CELL_M) + 1):
        x = (cell + hash01(cell, 61)) * _CRACK_CELL_M
        if not x0 + 0.4 < x < x1 - 0.4:
            continue
        y = _y_at(top, xs, x)
        lean = (hash01(cell, 62) - 0.5) * 0.3
        if hash01(cell, 63) < 0.5:
            a = camera.world_to_screen(x, y - 0.01)
            b = camera.world_to_screen(x + lean, y - _THICK_M * 0.8)
            canvas.line(a, b, width, (*theme.shade(theme.ICE, 0.7), 200))
        else:
            a = camera.world_to_screen(x, y - 0.035)
            b = camera.world_to_screen(x + 0.35, _y_at(top, xs, x + 0.35) - 0.035)
            canvas.line(a, b, max(1.0, camera.scale(0.02)), (255, 255, 255, 190))
