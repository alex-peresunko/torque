"""Air physics in flight: drag, wing flutter and thin air."""

from tests.integration.sim import Sim, make_sim
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG
from torque.physics.wind import LIFT_GONE_M, AirFlow


def _sled() -> tuple[VehicleDesign, int, int]:
    """A skid plate with the core on it; returns the design, the plate and its end b."""
    d = VehicleDesign(name="sled")
    a, b = d.add_node(-1.0, 0.1), d.add_node(1.0, 0.1)
    core = d.add_node(0.0, 0.45, is_core=True)
    base = d.connect(a.id, b.id, LinkKind.SKID)
    d.connect(a.id, core.id, LinkKind.BEAM)
    d.connect(b.id, core.id, LinkKind.BEAM)
    return d, base.id, b.id


def _canopy() -> VehicleDesign:
    d = VehicleDesign(name="canopy")
    left, right = d.add_node(-1.25, 0.8), d.add_node(1.25, 0.8)
    core = d.add_node(0.0, 0.0, is_core=True)
    d.connect(left.id, right.id, LinkKind.WING)
    d.connect(left.id, core.id, LinkKind.BEAM)
    d.connect(right.id, core.id, LinkKind.BEAM)
    return d


def _throw(sim: Sim, vx: float) -> None:
    for body in sim.world.space.bodies:
        if body.body_type == body.DYNAMIC:
            body.velocity = (vx, 0.0)


def test_air_drag_slows_a_fast_vehicle() -> None:
    sim = make_sim(_sled()[0], drop_height=30.0)
    _throw(sim, 40.0)
    sim.run(1.0)
    vx = sim.vehicle.velocity[0]
    assert vx < 36.0  # noticeably slowed
    assert vx > 20.0  # but not stopped dead


def test_wing_flutters_and_snaps_above_its_top_speed() -> None:
    def fly(headwind: float) -> Sim:
        sim = make_sim(_canopy(), drop_height=12.0)
        sim.vehicle.air = AirFlow(headwind, 0.0, ground=0.0)
        sim.run(1.0)
        return sim

    wing = DEFAULT_CATALOG.wing
    top = wing.top_speed_for(2.5)
    calm = fly(-0.5 * top)
    assert calm.vehicle.broken_count == 0
    stormy = fly(-1.4 * top)
    links = stormy.vehicle.links.values()
    snapped = [lk for lk in links if lk.kind is LinkKind.WING and lk.broken]
    assert snapped  # flutter tore the wing off


def test_fluttering_shows_before_it_snaps() -> None:
    sim = make_sim(_canopy(), drop_height=12.0)
    top = DEFAULT_CATALOG.wing.top_speed_for(2.5)
    sim.vehicle.air = AirFlow(-1.2 * top, 0.0, ground=0.0)
    sim.run(0.2)
    wing = next(lk for lk in sim.vehicle.links.values() if lk.kind is LinkKind.WING)
    assert not wing.broken
    assert sim.vehicle.wing_shake > 0.0
    assert wing.stress > 0.0


def test_wings_hold_nothing_up_in_thin_air() -> None:
    def fall(height_above_ground: float) -> float:
        sim = make_sim(_canopy(), drop_height=12.0)
        ground = sim.vehicle.position[1] - height_above_ground
        sim.vehicle.air = AirFlow(ground=ground)
        sim.run(1.2)
        return sim.vehicle.core.body.velocity.y

    low, high = fall(5.0), fall(LIFT_GONE_M + 5.0)
    assert low > -6.0  # the wing holds it up
    assert high < -10.0  # thin air: it drops like a stone (free fall: -11.8)
