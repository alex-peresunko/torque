"""The wind pushes floating and flying vehicles about, and barely touches ground ones."""

import dataclasses

from tests.factories import make_buggy
from tests.integration.sim import make_sim
from torque.config import Config, TerrainConfig
from torque.domain.design import LinkKind, VehicleDesign
from torque.physics.session import RunSession
from torque.physics.wind import AirFlow


def _balloon_kite() -> VehicleDesign:
    d = VehicleDesign(name="kite")
    a, b = d.add_node(-0.8, 0.2), d.add_node(0.8, 0.2)
    core = d.add_node(0.0, 0.8, is_core=True)
    d.connect(a.id, b.id, LinkKind.BEAM)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    for node in (a, b, core):
        d.add_balloon(node.id)
    return d


def test_the_wind_carries_a_balloon_craft_faster_the_higher_it_flies() -> None:
    # blowing forward here: the start wall would stop a craft blown back
    sim = make_sim(_balloon_kite())
    sim.vehicle.air = AirFlow(8.0, 0.0, ground=0.0)
    sim.run(0.5)
    low_speed = sim.vehicle.velocity[0]
    sim.run(2.5)
    assert sim.vehicle.position[1] > 8.0
    assert sim.vehicle.velocity[0] > 6.0  # carried along with the wind up here
    assert low_speed < 0.6 * sim.vehicle.velocity[0]


def test_a_buggy_on_the_ground_barely_feels_a_gale() -> None:
    def drive(air: AirFlow) -> float:
        sim = make_sim(make_buggy())
        sim.vehicle.air = air
        sim.vehicle.set_throttle(1.0)
        sim.run(6.0)
        return sim.vehicle.position[0]

    calm = drive(AirFlow())
    windy = drive(AirFlow(-12.0, 0.0, ground=0.0))
    assert windy > 0.9 * calm


def test_the_session_blows_the_zone_wind_and_can_turn_it_off() -> None:
    windy = RunSession(make_buggy(), 3, Config())
    still = RunSession(
        make_buggy(), 3, Config(terrain=dataclasses.replace(TerrainConfig(), wind=False))
    )
    breezy_from = windy.terrain.generator.plan.zone(1).start + 15.0
    while windy.vehicle.position[0] < breezy_from and windy.time < 40.0:
        windy.step()
        still.step()
    assert windy.vehicle.air.wx < -1.0
    assert (still.vehicle.air.wx, still.vehicle.air.wy) == (0.0, 0.0)
