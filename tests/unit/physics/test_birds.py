"""Bird flocks: where they fly and how."""

from torque.config import TerrainConfig
from torque.physics.birds import HEIGHT_M, Birds, Flock
from torque.physics.terrain import TerrainGenerator
from torque.physics.terrain.zones import ZoneKind


def _birds(seed: int) -> Birds:
    return Birds(TerrainGenerator(seed, TerrainConfig()))


def test_the_first_hills_have_a_flock_and_caves_and_the_start_never_do() -> None:
    for seed in range(1, 6):
        birds = _birds(seed)
        plan = birds.generator.plan
        assert any(f.zone_index == 1 for f in birds.flocks_between(0.0, plan.zone(2).start))
        for i in range(25):
            zone = plan.zone(i)
            flocks = [f for f in birds.flocks_between(zone.start, zone.end) if f.zone_index == i]
            if i == 0 or zone.kind is ZoneKind.CAVE:
                assert not flocks
            for flock in flocks:
                assert HEIGHT_M[0] <= flock.height <= HEIGHT_M[1]
                assert zone.start < flock.x - flock.span and flock.x + flock.span < zone.end


def test_flocks_are_reproducible() -> None:
    assert _birds(4).flocks_between(0.0, 2000.0) == _birds(4).flocks_between(0.0, 2000.0)


def test_a_flock_sweeps_to_and_fro_in_a_v_over_its_stretch() -> None:
    flock = Flock(1, 100.0, 5.0, 10.0, rate=0.4, phase=0.0, count=5)
    xs = [flock.center_x(t * 0.1) for t in range(200)]
    assert min(xs) >= 90.0 - 1e-9 and max(xs) <= 110.0 + 1e-9
    headings = {flock.heading(t * 0.1) for t in range(200)}
    assert headings == {-1.0, 1.0}
    birds = flock.birds(0.0, hill=2.0)
    assert len(birds) == 5
    leader = birds[0]
    assert all(x < leader[0] for x, _ in birds[1:])  # flying right, the rest trail behind
    assert all(abs(y - 7.0) < 1.6 for _, y in birds)
