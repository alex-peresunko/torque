import itertools
import random
import statistics
from dataclasses import replace

import pymunk
import pytest

from torque.config import PhysicsConfig, TerrainConfig
from torque.physics.terrain import Feature, FeatureKind, TerrainGenerator, TerrainStream, ZoneKind
from torque.physics.terrain.features import BUILDERS
from torque.physics.terrain.zones import FIRST_CYCLE, STYLES
from torque.physics.world import PhysicsWorld

CFG = TerrainConfig()


def heights(gen: TerrainGenerator, start: float, end: float, step: float = 0.5) -> list[float]:
    n = int((end - start) / step)
    return [gen.height(start + k * step) for k in range(n)]


def test_same_seed_same_track_different_seed_differs() -> None:
    a, b, c = TerrainGenerator(42, CFG), TerrainGenerator(42, CFG), TerrainGenerator(43, CFG)
    assert heights(a, 0, 300) == heights(b, 0, 300)
    assert heights(a, 0, 300) != heights(c, 0, 300)


def test_start_pad_is_flat_and_continuous_after() -> None:
    gen = TerrainGenerator(1, CFG)
    assert all(h == 0.0 for h in heights(gen, -10, CFG.start_pad_m))
    # no step at the pad edge
    assert abs(gen.height(CFG.start_pad_m + 0.01)) < 0.001


def max_slope(gen: TerrainGenerator, start: float, end: float, step: float = 0.5) -> float:
    hs = heights(gen, start, end, step)
    return max(abs(b - a) / step for a, b in itertools.pairwise(hs))


def test_early_track_is_gentle() -> None:
    for seed in range(1, 6):
        gen = TerrainGenerator(seed, CFG)
        assert max_slope(gen, 0, CFG.start_pad_m + CFG.first_zone_m) < 0.35  # under ~20 degrees


def test_first_cycle_introduces_every_zone_in_order() -> None:
    gen = TerrainGenerator(5, CFG)
    gen.zone_at(2000.0)
    zones = gen.plan.zones
    assert zones[0].kind is ZoneKind.MEADOW
    assert zones[0].start == CFG.start_pad_m
    n = len(FIRST_CYCLE)
    assert [z.kind for z in zones[1 : n + 1]] == list(FIRST_CYCLE)
    for a, b in itertools.pairwise(zones):
        assert a.end == b.start
    hard = [z for z in zones if z.kind is not ZoneKind.MEADOW]
    assert [z.level for z in hard] == list(range(1, len(hard) + 1))
    assert all(b.severity >= a.severity for a, b in itertools.pairwise(hard))
    assert any(z.kind is ZoneKind.MEADOW for z in zones[n + 1 :])  # rests appear later
    later = [z.kind for z in hard[len(FIRST_CYCLE) :]]
    assert all(a is not b for a, b in itertools.pairwise(later))


def test_zone_at_matches_ranges_and_pad_maps_to_meadow() -> None:
    gen = TerrainGenerator(9, CFG)
    assert gen.zone_at(-5.0).index == 0
    for x in (20.0, 150.5, 333.3, 999.0):
        zone = gen.zone_at(x)
        assert zone.start <= x < zone.end


def test_features_stay_inside_their_zone_margins() -> None:
    gen = TerrainGenerator(11, CFG)
    gen.zone_at(1500.0)
    kinds_seen = set()
    for zone in gen.plan.zones:
        for a, b in itertools.pairwise(zone.features):
            assert a.end <= b.start
        for f in zone.features:
            kinds_seen.add(f.kind)
            assert zone.start + CFG.feature_margin_m <= f.start
            assert f.end <= zone.end - CFG.feature_margin_m
            allowed = {k for k, _ in STYLES[zone.kind].features}
            if zone.kind is ZoneKind.GAUNTLET:
                allowed.add(FeatureKind.CHASM)  # under its bridges
            assert f.kind in allowed
    assert kinds_seen == set(FeatureKind) - {FeatureKind.STALACTITE}  # roofs, not ground


def test_features_grow_with_severity() -> None:
    rng_a, rng_b = random.Random(1), random.Random(1)
    small = BUILDERS[FeatureKind.MESA](rng_a, 0.0, 1.0)
    big = BUILDERS[FeatureKind.MESA](rng_b, 0.0, 2.0)
    assert max(h for _, h in big.knots) > max(h for _, h in small.knots)


def test_feature_profile_interpolates_and_is_zero_outside() -> None:
    f = Feature(FeatureKind.MESA, ((10.0, 0.0), (11.0, 1.0), (13.0, 1.0), (13.5, 0.0)))
    assert f.height(9.0) == 0.0
    assert f.height(10.5) == 0.5
    assert f.height(12.0) == 1.0
    assert f.height(14.0) == 0.0
    assert f.knot_xs(10.5, 13.0) == [11.0, 13.0]


def test_feature_must_return_to_zero() -> None:
    with pytest.raises(ValueError, match="zero height"):
        Feature(FeatureKind.MESA, ((0.0, 0.0), (1.0, 0.5)))
    with pytest.raises(ValueError, match="sorted"):
        Feature(FeatureKind.MESA, ((0.0, 0.0), (2.0, 0.5), (1.0, 0.0)))


def test_height_is_continuous_across_zone_boundaries() -> None:
    gen = TerrainGenerator(4, CFG)
    gen.zone_at(1200.0)
    for zone in gen.plan.zones[1:]:
        b = zone.start
        assert abs(gen.height(b - 1e-4) - gen.height(b + 1e-4)) < 1e-2


def test_chunks_sample_every_feature_corner() -> None:
    world = PhysicsWorld(PhysicsConfig())
    gen = TerrainGenerator(2, CFG)
    stream = TerrainStream(gen, world.space)
    zone = next(z for z in (gen.plan.zone(i) for i in range(10)) if z.features)
    feature = zone.features[0]
    index = int(feature.start // CFG.chunk_length_m)
    xs = stream.sample_xs(index)
    lo, hi = index * CFG.chunk_length_m, (index + 1) * CFG.chunk_length_m
    for k in feature.knot_xs(lo, hi):
        if lo < k < hi:
            assert any(abs(x - k) < 1e-6 for x in xs)
    assert xs[0] == lo
    assert xs[-1] == hi
    assert xs == sorted(xs)


def test_later_track_is_rougher_than_the_opening() -> None:
    gen = TerrainGenerator(7, CFG)
    early = statistics.pstdev(heights(gen, 20, 120, 0.25))
    late = statistics.pstdev(heights(gen, 800, 2400, 0.25))  # many zones, calm ones too
    assert late > 2 * early


def test_amplitude_scale_zero_is_flat() -> None:
    gen = TerrainGenerator(7, replace(CFG, amplitude_scale=0.0))
    assert set(heights(gen, 0, 2000, 7.0)) == {0.0}


def test_stream_chunks_are_contiguous_and_recycled() -> None:
    world = PhysicsWorld(PhysicsConfig())
    stream = TerrainStream(TerrainGenerator(3, CFG), world.space)
    stream.update(0.0)
    chunks = stream.chunks
    for left, right in itertools.pairwise(chunks):
        assert left.points[-1] == pytest.approx(right.points[0])
    first_index = chunks[0].index

    stream.update(500.0)
    assert stream.chunks[0].index > first_index
    assert all(c.index * CFG.chunk_length_m <= 500 + CFG.generate_ahead_m for c in stream.chunks)
    # old shapes were removed: only the start wall and the loaded chunks' shapes remain
    assert len(world.space.shapes) == 1 + sum(len(c.shapes) for c in stream.chunks)


def test_terrain_shapes_are_static_and_collide() -> None:
    world = PhysicsWorld(PhysicsConfig())
    stream = TerrainStream(TerrainGenerator(3, CFG), world.space)
    stream.update(0.0)
    ball = pymunk.Body(1, pymunk.moment_for_circle(1, 0, 0.5))
    ball.position = (5, 3)
    world.space.add(ball, pymunk.Circle(ball, 0.5))
    for _ in range(240):
        world.step()
    assert abs(ball.position.y - 0.5) < 0.1
    assert abs(world.time - 2.0) < 1e-9


def test_surface_queries_follow_the_physical_ground_line() -> None:
    world = PhysicsWorld(PhysicsConfig())
    stream = TerrainStream(TerrainGenerator(9, CFG), world.space)
    stream.update(60.0)
    for x in (3.0, 47.3, 101.9):
        y = stream.surface_y(x)
        assert y is not None
        assert abs(y - stream.generator.height(x)) < 0.25
    assert stream.surface_y(10_000.0) is None
    nx, ny = stream.normal_at(5.0)
    assert (nx, ny) == pytest.approx((0.0, 1.0))
    hit = stream.crossing((5.0, 1.0), (5.2, -1.0))
    assert hit is not None
    (px, py), normal = hit
    assert py == pytest.approx(0.0, abs=1e-9)
    assert 5.0 < px < 5.2
    assert normal == pytest.approx((0.0, 1.0))
    assert stream.crossing((5.0, 1.0), (6.0, 0.5)) is None
