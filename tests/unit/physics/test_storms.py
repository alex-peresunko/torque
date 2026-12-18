"""Storm clouds: where they hang and when they strike."""

import pytest

from torque.config import TerrainConfig
from torque.physics.storms import (
    BASE_M,
    REACH_M,
    WARNING_S,
    StormCloud,
    Storms,
)
from torque.physics.terrain import TerrainGenerator
from torque.physics.terrain.zones import ZoneKind


def _storms(seed: int) -> Storms:
    return Storms(TerrainGenerator(seed, TerrainConfig()))


def test_the_first_rock_field_has_a_storm_and_rests_and_caves_never_do() -> None:
    for seed in range(1, 6):
        storms = _storms(seed)
        plan = storms.generator.plan
        second = plan.zone(2)
        assert storms.clouds_between(second.start, second.end)
        for i in range(25):
            zone = plan.zone(i)
            clouds = [c for c in storms.clouds_between(zone.start, zone.end) if c.zone_index == i]
            if zone.kind in (ZoneKind.MEADOW, ZoneKind.CAVE) or i < 2:
                assert not clouds
            for cloud in clouds:
                above = cloud.base - storms.generator.hill_height(cloud.x)
                assert BASE_M[0] <= above <= BASE_M[1]


def test_clouds_are_reproducible() -> None:
    assert _storms(3).clouds_between(0.0, 2000.0) == _storms(3).clouds_between(0.0, 2000.0)


def _cloud() -> StormCloud:
    return StormCloud(2, 100.0, 8.0, 4.0, period=5.0, phase=1.0, sway_phase=0.0)


def test_a_cloud_strikes_once_per_beat_after_flickering() -> None:
    cloud = _cloud()
    dt = 1 / 120
    times = [k * dt for k in range(round(20.0 / dt))]
    strikes = [t for t in times if cloud.strikes_between(t - dt, t)]
    assert len(strikes) == 4
    assert strikes[1] - strikes[0] == pytest.approx(5.0, abs=dt)
    first = strikes[0]
    assert cloud.charge(first - WARNING_S - 0.1) == 0.0
    assert 0.0 < cloud.charge(first - WARNING_S / 2) < 1.0
    assert cloud.charge(first - dt) > 0.95


def test_a_cloud_reaches_only_a_little_below_itself() -> None:
    cloud = _cloud()
    cx = cloud.center_x(0.0)
    assert cloud.in_reach(cx, cloud.base - REACH_M + 0.1, 0.0)
    assert not cloud.in_reach(cx, cloud.base - REACH_M - 0.1, 0.0)
    assert not cloud.in_reach(cx + cloud.half_width + 0.1, cloud.base, 0.0)
