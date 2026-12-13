import pytest

from torque.game.render.camera import Camera


def make() -> Camera:
    return Camera((100, 0, 800, 600), pixels_per_metre=50, center=(2.0, 1.0))


def test_round_trip_and_y_flip() -> None:
    cam = make()
    assert cam.world_to_screen(2.0, 1.0) == (500, 300)
    sx, sy = cam.world_to_screen(3.0, 2.0)
    assert (sx, sy) == (550, 250)  # +x right, +y up
    assert cam.screen_to_world(sx, sy) == pytest.approx((3.0, 2.0))
    assert cam.scale(2) == 100


def test_visible_range() -> None:
    lo, hi = make().visible_x_range(margin_m=0)
    assert (lo, hi) == pytest.approx((-6.0, 10.0))
    lo, hi = make().visible_y_range(margin_m=0)
    assert (lo, hi) == pytest.approx((-5.0, 7.0))


def test_zoom_keeps_anchor_fixed_and_is_clamped() -> None:
    cam = make()
    anchor = (700.0, 100.0)
    before = cam.screen_to_world(*anchor)
    cam.zoom(1.5, anchor)
    assert cam.screen_to_world(*anchor) == pytest.approx(before)
    cam.zoom(1000)
    assert cam.ppm == cam.zoom_limits[1]
    cam.zoom(1e-6)
    assert cam.ppm == cam.zoom_limits[0]


def test_follow_converges() -> None:
    cam = make()
    for _ in range(300):
        cam.follow((10.0, 5.0), 1 / 60)
    assert (cam.cx, cam.cy) == pytest.approx((10.0, 5.0), abs=1e-3)
