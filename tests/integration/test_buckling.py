"""Long beams fold when squeezed, though they take the full pull."""

import math

import pytest

from tests.factories import make_buggy
from tests.integration.sim import Sim, make_sim
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG, Catalog, JointStrength
from torque.physics.joint_force import pivot_impulse
from torque.physics.vehicle import LinkPart, squeeze

JOINTS = DEFAULT_CATALOG.joints


def _tripod(leg: float, ballast: int = 5) -> VehicleDesign:
    """Two legs of the given length under a weighted core, with a tie between the feet.
    The tie comes first, then the legs."""
    d = VehicleDesign(name="tripod")
    half = 0.6 * leg
    a, b = d.add_node(-half, 0.1), d.add_node(half, 0.1)
    core = d.add_node(0.0, 0.1 + 0.8 * leg, is_core=True)
    for p, q in ((a, b), (a, core), (b, core)):
        d.connect(p.id, q.id, LinkKind.BEAM)
    d.change_ballast(core.id, ballast)
    return d


def _beams(sim: Sim) -> list[LinkPart]:
    return list(sim.vehicle.links.values())


def test_the_joint_force_vector_agrees_with_pymunk() -> None:
    # guards physics/joint_force.py against a pymunk release with another memory layout
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(1.0)
    for _ in range(40):
        sim.run(0.05)
        for link in _beams(sim):
            for joint in link.joints:
                assert pivot_impulse(joint).length == pytest.approx(joint.impulse)  # type: ignore[arg-type]


def test_legs_are_squeezed_and_the_tie_is_pulled() -> None:
    sim = make_sim(_tripod(2.5))
    sim.run(6.0)
    tie, *legs = _beams(sim)
    # the core's 55 kg, half of each 5 kg leg, shared by two legs sloping 0.8 up
    each = (55.0 + 5.0) * 9.81 / 2 / 0.8
    for leg in legs:
        assert squeeze(leg) / sim.world.dt == pytest.approx(each, rel=0.03)
        assert leg.push == pytest.approx(each, rel=0.03)
    assert squeeze(tie) < 0.0
    assert tie.push < 0.0


def test_only_long_beams_buckle_early() -> None:
    assert JOINTS.buckling(1.0) == JOINTS.beam
    assert JOINTS.buckling(2.0) == JOINTS.beam
    assert JOINTS.buckling(4.0) == pytest.approx(JOINTS.beam / 4)
    assert JointStrength(scale=2.0).buckling(3.0) == pytest.approx(2 * JOINTS.buckling(3.0))
    short = make_sim(_tripod(1.2))
    assert all(math.isinf(link.buckle_force) for link in _beams(short))


def test_an_overloaded_long_leg_folds() -> None:
    weak = Catalog(joints=JointStrength(beam_n=1_000.0))
    sim = make_sim(_tripod(3.5), catalog=weak)  # each leg carries about 0.4 kN, folds at 0.33
    sim.run(1.0)
    _, *legs = _beams(sim)
    folded = [leg for leg in legs if leg.buckled]
    assert folded and all(leg.broken for leg in folded)
    assert not any(leg.load > leg.break_force for leg in folded)


def test_a_pull_never_folds_a_beam() -> None:
    # as strong as the legs need, so only the tie (pulled far past its folding load) is at risk
    sim = make_sim(_tripod(2.5))
    tie = _beams(sim)[0]
    tie.buckle_force = 1.0
    sim.run(4.0)
    assert tie.load > 50.0
    assert not tie.buckled


def test_stress_shows_a_leg_near_folding() -> None:
    sim = make_sim(_tripod(3.2, ballast=2))
    sim.run(3.0)
    leg = _beams(sim)[1]
    assert leg.stress == pytest.approx(leg.push / leg.buckle_force)
    assert leg.stress > leg.load / leg.break_force
