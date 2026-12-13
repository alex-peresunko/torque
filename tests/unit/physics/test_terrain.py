import itertools
import statistics
from dataclasses import replace

import pymunk

from torque.config import PhysicsConfig, TerrainConfig
from torque.physics.terrain import TerrainGenerator, TerrainStream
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
    assert abs(gen.height(CFG.start_pad_m + 0.5)) < 0.001


def max_slope(gen: TerrainGenerator, start: float, end: float, step: float = 0.5) -> float:
    hs = heights(gen, start, end, step)
    return max(abs(b - a) / step for a, b in itertools.pairwise(hs))


def test_terrain_gets_rougher_with_distance() -> None:
    gen = TerrainGenerator(7, CFG)
    early = statistics.pstdev(heights(gen, 20, 120))
    late = statistics.pstdev(heights(gen, 700, 800))
    assert late > 3 * early
    assert max_slope(gen, 700, 1000) > 2 * max_slope(gen, 20, 120)


def test_early_track_is_gentle() -> None:
    for seed in range(1, 6):
        gen = TerrainGenerator(seed, CFG)
        assert max_slope(gen, 0, 100) < 0.35  # under ~20 degrees


def test_difficulty_ramps_then_keeps_growing() -> None:
    gen = TerrainGenerator(7, CFG)
    pad, ramp = CFG.start_pad_m, CFG.ramp_distance_m
    assert gen.difficulty(0) == 0.0
    assert gen.difficulty(pad + ramp / 2) == 0.5
    assert gen.difficulty(pad + ramp + 1000) == 1.0 + CFG.overdrive_per_km
    full = gen.layer_amplitudes(pad + ramp)
    assert all(a > 0 for a in full)
    assert gen.layer_amplitudes(pad + ramp + 2000)[0] > full[0]


def test_amplitude_scale_zero_is_flat() -> None:
    gen = TerrainGenerator(7, replace(CFG, amplitude_scale=0.0))
    assert set(heights(gen, 0, 2000, 7.0)) == {0.0}


def test_stream_chunks_are_contiguous_and_recycled() -> None:
    world = PhysicsWorld(PhysicsConfig())
    stream = TerrainStream(TerrainGenerator(3, CFG), world.space)
    stream.update(0.0)
    chunks = stream.chunks
    for left, right in itertools.pairwise(chunks):
        assert left.points[-1] == right.points[0]
    first_index = chunks[0].index
    shapes_before = len(world.space.shapes)

    stream.update(500.0)
    assert stream.chunks[0].index > first_index
    assert all(c.index * CFG.chunk_length_m <= 500 + CFG.generate_ahead_m for c in stream.chunks)
    # old shapes were removed, so the count stays bounded
    assert len(world.space.shapes) <= shapes_before * 2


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
