"""Polygon triangulation for the GPU canvas (pure Python and numpy, no OpenGL needed)."""

import numpy as np

from torque.game.render.gl.geometry import is_convex, triangle_indices


def _area(points: np.ndarray, indices: np.ndarray) -> float:
    tri = points[indices].reshape(-1, 3, 2)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    cross = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    return float(np.abs(cross).sum() / 2)


def test_convexity() -> None:
    assert is_convex([(0, 0), (4, 0), (4, 3), (0, 3)])
    assert is_convex([(0, 0), (2, 0), (4, 0), (4, 3)])  # collinear corners are fine
    assert not is_convex([(0, 0), (4, 0), (1, 1), (0, 4)])  # an arrowhead


def test_concave_polygon_is_covered_exactly() -> None:
    # terrain-like: a wavy top edge closed along the bottom
    top = [(x, 10 + 3 * np.sin(x / 3)) for x in range(0, 41)]
    points = np.array([*top, (40, 30), (0, 30)], dtype=np.float64)
    indices = triangle_indices(points)
    assert len(indices) % 3 == 0 and len(indices) > 0
    # shoelace area of the outline
    x, y = points[:, 0], points[:, 1]
    expected = abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2
    assert (
        _area(points, indices) == np.float64(expected).round(6)
        or abs(_area(points, indices) - expected) < 1e-6
    )


def test_degenerate_polygons_give_no_triangles() -> None:
    assert len(triangle_indices(np.zeros((2, 2)))) == 0
