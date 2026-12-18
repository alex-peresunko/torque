"""The wind field: levels per zone, growth with height, gusts, smooth zone changes."""

import pytest

from torque.config import TerrainConfig
from torque.physics.terrain.zones import ZoneKind, ZonePlan
from torque.physics.wind import (
    FULL_AT_M,
    GROUND_SHARE,
    HIGH_AT_M,
    HIGH_BOOST,
    AirFlow,
    Wind,
    WindLevel,
    height_share,
    zone_wind,
)


def _wind(seed: int = 5) -> Wind:
    return Wind(seed, ZonePlan(seed, TerrainConfig()))


def test_the_start_is_calm_and_rests_are_breezy() -> None:
    wind = _wind()
    plan = wind.plan
    assert zone_wind(wind.seed, plan.zone(0)) is WindLevel.CALM
    assert zone_wind(wind.seed, plan.zone(1)) is WindLevel.BREEZE
    meadows = [plan.zone(i) for i in range(1, 30) if plan.zone(i).kind is ZoneKind.MEADOW]
    assert meadows
    assert all(zone_wind(wind.seed, z) is WindLevel.BREEZE for z in meadows)


def test_later_zones_mix_breezes_and_gales() -> None:
    levels = {
        zone_wind(seed, ZonePlan(seed, TerrainConfig()).zone(i))
        for seed in range(1, 6)
        for i in range(2, 20)
    }
    assert {WindLevel.BREEZE, WindLevel.GALE} <= levels


def test_wind_grows_with_height() -> None:
    assert height_share(0.0) == pytest.approx(GROUND_SHARE)
    assert height_share(-3.0) == pytest.approx(GROUND_SHARE)
    assert height_share(FULL_AT_M) == pytest.approx(1.0)
    assert height_share(HIGH_AT_M + 10.0) == pytest.approx(1.0 + HIGH_BOOST)
    shares = [height_share(h * 0.5) for h in range(80)]
    assert shares == sorted(shares)


def test_air_flow_is_measured_from_its_ground() -> None:
    air = AirFlow(-10.0, 2.0, ground=50.0)
    assert air.at(50.0 + FULL_AT_M) == pytest.approx((-10.0, 2.0))
    assert air.at(50.0) == pytest.approx((-10.0 * GROUND_SHARE, 2.0 * GROUND_SHARE))


def test_wind_is_a_gusty_headwind_with_updrafts_and_downdrafts() -> None:
    wind = _wind()
    x = next(z for i in range(2, 30) if (z := wind.plan.zone(i)).kind is not ZoneKind.MEADOW)
    mid = 0.5 * (x.start + x.end)
    flows = [wind.flow(mid, 0.0, t * 0.25) for t in range(400)]
    assert all(f.wx < 0.0 for f in flows)
    speeds = [-f.wx for f in flows]
    assert max(speeds) > 1.5 * min(speeds)
    assert min(f.wy for f in flows) < 0.0 < max(f.wy for f in flows)


def test_wind_is_reproducible() -> None:
    a, b = _wind(9), _wind(9)
    for x, t in ((30.0, 1.0), (200.0, 17.5), (610.0, 80.25)):
        assert a.flow(x, 1.0, t) == b.flow(x, 1.0, t)


def test_wind_changes_smoothly_between_zones() -> None:
    wind = _wind()
    for i in range(1, 12):
        edge = wind.plan.zone(i).start
        step = abs(wind.mean_speed(edge + 0.05) - wind.mean_speed(edge - 0.05))
        assert step < 0.2
