"""Wheels raise dust where they roll on the ground, and never while airborne."""

from tests.factories import make_buggy
from tests.integration.sim import make_sim
from torque.game.render.dust import Dust

BROWN = (150, 110, 70)


def test_a_driving_buggy_raises_dust_that_fades_away() -> None:
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(1.0)
    dust = Dust(seed=3)
    height = sim.terrain.generator.height
    for _ in range(90):
        sim.run(1 / 60)
        dust.update(1 / 60, sim.vehicle, height, lambda _x: BROWN)
    assert len(dust.puffs) > 10
    assert all(p.color == BROWN for p in dust.puffs)
    behind = sum(p.x < sim.vehicle.position[0] for p in dust.puffs)
    assert behind > len(dust.puffs) / 2  # thrown back from the wheels

    sim.vehicle.set_throttle(0.0)
    for _ in range(240):  # dust settles once it is no longer raised
        dust.update(1 / 60, sim.vehicle, lambda _x: -100.0, lambda _x: BROWN)
    assert dust.puffs == []


def test_an_airborne_buggy_raises_no_dust() -> None:
    sim = make_sim(make_buggy(), drop_height=3.0)
    dust = Dust()
    for _ in range(10):
        sim.run(1 / 60)
        dust.update(1 / 60, sim.vehicle, sim.terrain.generator.height, lambda _x: BROWN)
    assert dust.puffs == []
