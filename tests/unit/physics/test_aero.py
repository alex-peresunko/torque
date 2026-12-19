"""Air numbers: thin air high up, stronger wind high up, stall and wing top speeds."""

import pytest

from torque.domain.parts import DEFAULT_CATALOG
from torque.physics.vehicle import stall_share
from torque.physics.wind import (
    FULL_AT_M,
    HIGH_AT_M,
    HIGH_BOOST,
    LIFT_FULL_M,
    LIFT_GONE_M,
    AirFlow,
    height_share,
    lift_share,
)

WING = DEFAULT_CATALOG.wing


def test_wings_keep_their_lift_low_down_and_lose_it_high_up() -> None:
    assert lift_share(0.0) == 1.0
    assert lift_share(LIFT_FULL_M) == 1.0
    assert 0.0 < lift_share((LIFT_FULL_M + LIFT_GONE_M) / 2) < 1.0
    assert lift_share(LIFT_GONE_M) == 0.0
    assert lift_share(LIFT_GONE_M + 100.0) == 0.0
    shares = [lift_share(h * 0.5) for h in range(100)]
    assert shares == sorted(shares, reverse=True)


def test_thin_air_is_measured_from_the_ground() -> None:
    air = AirFlow(ground=100.0)
    assert air.lift_at(100.0 + LIFT_FULL_M) == 1.0
    assert air.lift_at(100.0 + LIFT_GONE_M) == 0.0


def test_wind_keeps_growing_well_above_the_old_cap() -> None:
    assert height_share(25.0) < height_share(40.0) < height_share(HIGH_AT_M)
    assert height_share(FULL_AT_M + 15.0) > 1.3
    assert height_share(HIGH_AT_M) == pytest.approx(1.0 + HIGH_BOOST)
    assert height_share(HIGH_AT_M + 50.0) == pytest.approx(1.0 + HIGH_BOOST)


def test_wings_stall_past_their_angle() -> None:
    assert stall_share(0.0, WING) == 1.0
    assert stall_share(WING.stall_deg, WING) == 1.0
    assert WING.stall_lift < stall_share(WING.stall_deg + 5.0, WING) < 1.0
    assert stall_share(WING.stall_deg + WING.stall_span_deg, WING) == pytest.approx(WING.stall_lift)
    assert stall_share(80.0, WING) == pytest.approx(WING.stall_lift)


def test_longer_wings_flutter_at_lower_speeds() -> None:
    short, long = WING.top_speed_for(WING.min_length), WING.top_speed_for(WING.max_length)
    assert long < short
    assert 20.0 < long < 30.0  # the longest wing gives way near 90 km/h


def test_skin_drag_caps_the_lift_to_drag_ratio() -> None:
    best = 1.0 / (2.0 * WING.skin_drag**0.5)  # flat plate with skin drag
    assert 5.0 < best < 10.0
