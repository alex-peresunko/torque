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


def _chase(cam: Camera, speed: float, seconds: float, *, use_velocity: bool) -> list[float]:
    """Follow a point moving right at ``speed``; return its screen x every frame."""
    xs = []
    x = 0.0
    for _ in range(round(seconds * 60)):
        x += speed / 60
        velocity = (speed, 0.0) if use_velocity else (0.0, 0.0)
        cam.follow((x, 1.0), 1 / 60, velocity=velocity)
        xs.append(cam.world_to_screen(x, 1.0)[0])
    return xs


def test_follow_with_velocity_has_no_steady_lag() -> None:
    cam = make()
    lagging = _chase(make(), 40.0, 5.0, use_velocity=False)
    tracking = _chase(cam, 40.0, 5.0, use_velocity=True)
    centre = 500
    assert lagging[-1] - centre > 7.0 * 50  # plain smoothing trails ~8 m behind
    assert abs(tracking[-1] - centre) < 0.5 * 50


@pytest.mark.parametrize("ppm", [15.0, 50.0, 240.0])
def test_keep_in_view_holds_a_fast_target_inside_the_margins(ppm: float) -> None:
    cam = Camera((100, 0, 800, 600), pixels_per_metre=ppm)
    x, y = 0.0, 0.0
    for step in range(600):
        # violent motion: 120 m/s sideways, jumping up and down
        x += 2.0
        y = 30.0 if (step // 20) % 2 else -30.0
        cam.follow((x, y), 1 / 60)
        cam.keep_in_view((x, y), margin=0.3)
        sx, sy = cam.world_to_screen(x, y)
        assert 500 - 0.7 * 400 - 1 <= sx <= 500 + 0.7 * 400 + 1
        assert 300 - 0.7 * 300 - 1 <= sy <= 300 + 0.7 * 300 + 1


def test_keep_in_view_leaves_a_centred_target_alone() -> None:
    cam = make()
    cam.keep_in_view((2.5, 1.2))
    assert (cam.cx, cam.cy) == (2.0, 1.0)
