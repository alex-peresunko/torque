"""Pure geometry for the GPU canvas: polygons to triangles. No OpenGL here, so it is
unit-tested everywhere, including CI without a GPU."""

from __future__ import annotations

from collections.abc import Sequence

import mapbox_earcut
import numpy as np

Point = tuple[float, float]


def is_convex(points: Sequence[Point]) -> bool:
    """True if the closed polygon turns the same way at every corner (collinear allowed)."""
    n = len(points)
    sign = 0.0
    for i in range(n):
        ax, ay = points[i]
        bx, by = points[(i + 1) % n]
        cx, cy = points[(i + 2) % n]
        cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        if cross != 0.0:
            if sign == 0.0:
                sign = cross
            elif (cross > 0.0) != (sign > 0.0):
                return False
    return True


def triangle_indices(points: np.ndarray) -> np.ndarray:
    """Corner indices (three per triangle) covering the simple polygon ``points`` (n x 2)."""
    n = len(points)
    if n < 3:
        return np.empty(0, dtype=np.uint32)
    return mapbox_earcut.triangulate_float64(points, np.array([n], dtype=np.uint32))
