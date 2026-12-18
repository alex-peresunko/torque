"""Cavern zones: where caves are, how high their roofs hang."""

from torque.config import TerrainConfig
from torque.physics.terrain import TerrainGenerator
from torque.physics.terrain.caves import MIN_CLEAR_M, MIN_GAP_M, WOBBLE_M
from torque.physics.terrain.zones import FIRST_CYCLE, Zone, ZoneKind

CFG = TerrainConfig()


def _caves(seed: int, upto: float = 5000.0) -> list[Zone]:
    gen = TerrainGenerator(seed, CFG)
    gen.zone_at(upto)
    return [z for z in gen.plan.zones if z.kind is ZoneKind.CAVE]


def test_the_first_cycle_has_a_cavern_and_every_cavern_has_a_cave() -> None:
    assert ZoneKind.CAVE in FIRST_CYCLE
    for seed in (1, 2, 3):
        zones = _caves(seed)
        assert len(zones) >= 2
        for zone in zones:
            cave = zone.cave
            assert cave is not None
            assert zone.start < cave.start < cave.end < zone.end


def test_other_zones_and_flat_tracks_have_no_roof() -> None:
    gen = TerrainGenerator(4, CFG)
    gen.zone_at(2000.0)
    for zone in gen.plan.zones:
        mid = 0.5 * (zone.start + zone.end)
        assert (gen.roof(mid) is not None) == (zone.kind is ZoneKind.CAVE)
    flat = TerrainGenerator(4, TerrainConfig(amplitude_scale=0.0))
    flat.zone_at(2000.0)
    assert all(z.cave is None for z in flat.plan.zones)


def test_roofs_leave_room_to_drive_under_even_at_the_stalactites() -> None:
    for seed in range(1, 8):
        gen = TerrainGenerator(seed, CFG)
        for zone in _caves(seed):
            cave = zone.cave
            assert cave is not None
            assert cave.gap >= MIN_GAP_M
            assert cave.stalactites
            x = cave.start
            while x <= cave.end:
                assert cave.clearance(x) >= MIN_CLEAR_M - WOBBLE_M - 1e-9
                roof = gen.roof(x)
                assert roof is not None and roof > gen.hill_height(x)
                x += 0.25


def test_caves_are_reproducible() -> None:
    assert [z.cave for z in _caves(12)] == [z.cave for z in _caves(12)]
