from torque.config import GameRules, TerrainConfig
from torque.physics.pickups import BOX_OFFSET_M, FuelBoxes
from torque.physics.terrain import TerrainGenerator

CFG = TerrainConfig()


def boxes(seed: int) -> FuelBoxes:
    return FuelBoxes(TerrainGenerator(seed, CFG), GameRules())


def test_one_box_at_the_entrance_of_every_zone_after_the_first() -> None:
    fuel = boxes(7)
    found = fuel.between(0.0, 1_000.0)
    zones = [z for z in fuel.generator.plan.zones_between(0.0, 1_000.0) if z.index > 0]
    assert [b.zone_index for b in found] == [
        z.index for z in zones if z.start + BOX_OFFSET_M <= 1_000.0
    ]
    for box in found:
        zone = fuel.generator.plan.zone(box.zone_index)
        assert box.x == zone.start + BOX_OFFSET_M
        assert box.y == fuel.generator.height(box.x)
        assert fuel.generator.feature_at(box.x) is None


def test_boxes_are_the_same_for_a_seed() -> None:
    a = [(b.x, b.y) for b in boxes(11).between(0.0, 2_000.0)]
    b = [(b.x, b.y) for b in boxes(11).between(0.0, 2_000.0)]
    c = [(b.x, b.y) for b in boxes(12).between(0.0, 2_000.0)]
    assert a == b
    assert a != c


def test_collect_takes_a_box_once_and_next_after_skips_it() -> None:
    fuel = boxes(3)
    first = fuel.next_after(0.0)
    assert fuel.collect([(first.x - 3.0, first.y + 0.5)]) == []
    assert fuel.collect([(first.x, first.y + 0.5)]) == [first]
    assert first.collected
    assert fuel.collect([(first.x, first.y + 0.5)]) == []
    assert fuel.next_after(0.0).zone_index == first.zone_index + 1
