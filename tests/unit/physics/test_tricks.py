import math

from torque.physics.tricks import MIN_AIR_S, Trick, TrickKind, TrickTracker

DT = 1.0 / 120.0


def _run(tracker: TrickTracker, seconds: float, **state: object) -> list[Trick]:
    out: list[Trick] = []
    for _ in range(round(seconds / DT)):
        out += tracker.observe(DT, **state)  # type: ignore[arg-type]
    return out


GROUND = {"touching_wheels": {1, 2}, "other_touching": False, "x": 0.0, "front_wheel": 2}
AIR = {"touching_wheels": set(), "other_touching": False, "x": 0.0, "front_wheel": 2}


def test_short_hops_are_not_big_air() -> None:
    t = TrickTracker()
    _run(t, 0.5, frame_angle=0.0, **GROUND)
    _run(t, MIN_AIR_S * 0.7, frame_angle=0.0, **AIR)
    assert _run(t, 0.1, frame_angle=0.0, **GROUND) == []


def test_big_air_is_reported_on_landing_with_its_length() -> None:
    t = TrickTracker()
    _run(t, 0.5, frame_angle=0.0, **GROUND)
    assert _run(t, 1.5, frame_angle=0.0, **AIR) == []
    tricks = _run(t, 0.1, frame_angle=0.0, **GROUND)
    assert [k.kind for k in tricks] == [TrickKind.AIR]
    assert math.isclose(tricks[0].amount, 1.5, abs_tol=0.02)
    assert t.stats.best_air_s == tricks[0].amount


def _spin(t: TrickTracker, total: float, heading: float = 1.0) -> list[Trick]:
    out: list[Trick] = []
    steps = 120
    for i in range(steps + 1):
        out += t.observe(DT, frame_angle=total * i / steps, heading=heading, **AIR)  # type: ignore[arg-type]
    return out + t.observe(DT, frame_angle=total, heading=heading, **GROUND)  # type: ignore[arg-type]


def test_a_full_turn_nose_up_is_a_backflip() -> None:
    t = TrickTracker()
    kinds = [k.kind for k in _spin(t, math.tau)]
    assert TrickKind.BACKFLIP in kinds
    assert t.stats.flips == 1


def test_turning_the_other_way_is_a_frontflip_and_two_turns_count_twice() -> None:
    t = TrickTracker()
    tricks = [k for k in _spin(t, -2 * math.tau) if k.kind is not TrickKind.AIR]
    assert tricks == [Trick(TrickKind.FRONTFLIP, 2)]
    assert t.stats.flips == 2


def test_flip_direction_follows_the_heading() -> None:
    t = TrickTracker()
    assert TrickKind.FRONTFLIP in [k.kind for k in _spin(t, math.tau, heading=-1.0)]


def test_half_a_turn_is_no_flip() -> None:
    t = TrickTracker()
    assert all(k.kind is TrickKind.AIR for k in _spin(t, math.pi))


def test_a_wheelie_counts_the_distance_on_the_back_wheel() -> None:
    t = TrickTracker()
    out: list[Trick] = []
    for i in range(240):  # 8 m on the back wheel alone
        out += t.observe(
            DT,
            touching_wheels={1},
            other_touching=False,
            frame_angle=0.0,
            x=i * 8 / 240,
            front_wheel=2,
        )
    out += _run(t, 0.3, frame_angle=0.0, **GROUND)
    assert [k.kind for k in out] == [TrickKind.WHEELIE]
    assert math.isclose(out[0].amount, 8.0, rel_tol=0.02)


def test_dragging_the_frame_is_no_wheelie() -> None:
    t = TrickTracker()
    out: list[Trick] = []
    for i in range(240):
        out += t.observe(
            DT,
            touching_wheels={1},
            other_touching=True,
            frame_angle=0.0,
            x=i * 8 / 240,
            front_wheel=2,
        )
    assert out == []
