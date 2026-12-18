"""The Gauntlet's plan: one of each obstacle first, a chasm under every bridge, and motions
that are pure functions of time."""

import itertools
import math

import pytest

from torque.config import TerrainConfig
from torque.physics.terrain import FeatureKind, TerrainGenerator, ZoneKind
from torque.physics.terrain.gauntlet import ObstacleKind, lift, swing, warning
from torque.physics.terrain.zones import FIRST_CYCLE, Zone

CFG = TerrainConfig()


def _gauntlet(seed: int) -> Zone:
    gen = TerrainGenerator(seed, CFG)
    return next(z for i in range(1, 40) if (z := gen.plan.zone(i)).kind is ZoneKind.GAUNTLET)


def test_the_gauntlet_is_in_the_first_cycle() -> None:
    assert ZoneKind.GAUNTLET in FIRST_CYCLE


@pytest.mark.parametrize("seed", [1, 7, 11, 23])
def test_the_first_gauntlet_has_every_obstacle_once_in_order(seed: int) -> None:
    zone = _gauntlet(seed)
    kinds = [o.kind for o in zone.obstacles]
    assert sorted(kinds[:4]) == sorted(ObstacleKind)
    margin = CFG.feature_margin_m
    for a, b in zip(zone.obstacles, zone.obstacles[1:], strict=False):
        assert a.end < b.start
    assert zone.start + margin <= zone.obstacles[0].start
    assert zone.obstacles[-1].end <= zone.end - margin


@pytest.mark.parametrize("seed", [1, 7, 23])
def test_every_bridge_spans_a_chasm(seed: int) -> None:
    zone = _gauntlet(seed)
    chasms = [f for f in zone.features if f.kind is FeatureKind.CHASM]
    bridges = [o for o in zone.obstacles if o.kind is ObstacleKind.BRIDGE]
    assert len(chasms) == len(bridges) >= 1
    for chasm, bridge in zip(chasms, bridges, strict=True):
        assert (chasm.start, chasm.end) == pytest.approx((bridge.start, bridge.end))
        assert min(h for _, h in chasm.knots) <= -6.0


def test_no_obstacles_on_flat_test_ground() -> None:
    gen = TerrainGenerator(7, TerrainConfig(amplitude_scale=0.0))
    gen.zone_at(3000.0)
    assert all(not z.obstacles for z in gen.plan.zones)


def test_a_pendulum_swings_within_its_amplitude_and_its_rate_matches() -> None:
    ball = next(o for o in _gauntlet(7).obstacles if o.kind is ObstacleKind.PENDULUM)
    dt = 1e-4
    for k in range(50):
        t = k * 0.13
        angle, rate = swing(ball, t)
        assert abs(angle) <= ball.amount + 1e-9
        assert rate == pytest.approx((swing(ball, t + dt)[0] - angle) / dt, rel=1e-2, abs=1e-2)


def test_a_crusher_rises_to_its_clearance_and_slams_to_the_ground() -> None:
    crusher = next(o for o in _gauntlet(7).obstacles if o.kind is ObstacleKind.CRUSHER)
    heights = [lift(crusher, k * 0.01)[0] for k in range(round(crusher.period / 0.01))]
    assert max(heights) == pytest.approx(crusher.amount)
    assert min(heights) == 0.0
    assert all(0.0 <= h <= crusher.amount for h in heights)
    # it warns just before each drop
    drop = next(k for k, (a, b) in enumerate(itertools.pairwise(heights)) if b < a)
    assert warning(crusher, (drop - 5) * 0.01)
    assert math.isclose(lift(crusher, 1.234)[0], lift(crusher, 1.234 + crusher.period)[0])
