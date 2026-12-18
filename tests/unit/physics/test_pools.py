"""River basins: their water stands below both banks, and the shape maths is right."""

import math
import random

import pytest

from torque.config import TerrainConfig
from torque.physics.terrain import FeatureKind, TerrainGenerator, ZoneKind
from torque.physics.terrain.features import pool
from torque.physics.terrain.pools import FREEBOARD_M, Pool
from torque.physics.terrain.zones import FIRST_CYCLE
from torque.physics.vehicle import _circle_under, _segment_under


def _river(gen: TerrainGenerator) -> list[Pool]:
    i = next(i for i in range(1, 30) if gen.plan.zone(i).kind is ZoneKind.RIVER)
    zone = gen.plan.zone(i)
    return gen.pools_between(zone.start, zone.end)


def test_the_river_is_in_the_first_cycle() -> None:
    assert ZoneKind.RIVER in FIRST_CYCLE


@pytest.mark.parametrize("severity", [1.0, 2.0, 3.0])
def test_a_pool_is_a_basin_that_grows_with_severity(severity: float) -> None:
    f = pool(random.Random(3), 100.0, severity)
    assert f.kind is FeatureKind.POOL
    depths = [h for _, h in f.knots]
    assert min(depths) <= -1.6
    assert min(depths) >= -4.5
    assert f.end - f.start > 8.0


@pytest.mark.parametrize("seed", [1, 7, 23])
def test_water_stands_below_both_banks_and_over_the_floor(seed: int) -> None:
    gen = TerrainGenerator(seed, TerrainConfig())
    pools = _river(gen)
    assert pools
    for p in pools:
        banks = (gen.height(p.start), gen.height(p.end))
        assert min(banks) == pytest.approx(p.level + FREEBOARD_M)
        middle = (p.start + p.end) / 2
        assert gen.height(middle) < p.level - 1.0
        assert gen.water_level(middle) == p.level
    assert gen.water_level(pools[0].start - 1.0) is None


def test_no_water_on_flat_test_ground() -> None:
    gen = TerrainGenerator(7, TerrainConfig(amplitude_scale=0.0))
    assert gen.pools_between(0.0, 3000.0) == []


def test_circle_under_water() -> None:
    assert _circle_under(-1.0, 0.5) == 0.0
    assert _circle_under(1.0, 0.5) == 1.0
    assert _circle_under(0.0, 0.5) == pytest.approx(0.5)
    assert 0.0 < _circle_under(-0.3, 0.5) < 0.5 < _circle_under(0.3, 0.5) < 1.0
    assert _circle_under(-0.3, 0.5) + _circle_under(0.3, 0.5) == pytest.approx(1.0)


def test_segment_under_water() -> None:
    share, centre = _segment_under((0.0, -1.0), (0.0, 1.0), 0.0)
    assert share == pytest.approx(0.5)
    assert centre == pytest.approx((0.0, -0.5))
    assert _segment_under((0.0, 1.0), (2.0, 1.0), 0.0)[0] == 0.0
    share, centre = _segment_under((0.0, -1.0), (2.0, -1.0), 0.0)
    assert share == 1.0 and centre == (1.0, -1.0)
    assert math.isclose(_segment_under((0.0, 1.0), (0.0, -3.0), 0.0)[0], 0.75)
