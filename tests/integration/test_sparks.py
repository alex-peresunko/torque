"""Sparks fly where a tyre nearly bottoms out or the frame scrapes, and nowhere else."""

import pymunk

from tests.factories import make_buggy
from tests.integration.sim import FLAT, Sim, make_sim
from torque.config import Config
from torque.game.render.sparks import Sparks
from torque.physics.session import RunSession


def _watch(sim: Sim, sparks: Sparks, seconds: float) -> int:
    most = 0
    for _ in range(round(seconds * 120)):
        sim.run(1 / 120)
        sparks.update(1 / 120, sim.vehicle)
        most = max(most, len(sparks.sparks))
    return most


def test_a_gentle_buggy_throws_no_sparks() -> None:
    sim = make_sim(make_buggy())
    sim.vehicle.set_throttle(1.0)
    assert _watch(sim, Sparks(1), 3.0) == 0


def test_a_hard_landing_sparks_and_they_die_out() -> None:
    session = RunSession(make_buggy(), seed=1, config=Config(terrain=FLAT))
    for body in session.world.space.bodies:
        body.position += (0.0, 3.0)
    sparks = Sparks(1)
    most = 0
    for _ in range(180):
        session.step()
        sparks.update(1 / 120, session.vehicle, max(session.take_impacts(), default=0.0))
        most = max(most, len(sparks.sparks))
    assert most > 5
    for _ in range(120):
        sparks.update(1 / 120, session.vehicle)
    assert sparks.sparks == []


def test_frame_scraping_along_the_ground_sparks() -> None:
    sim = make_sim(make_buggy())
    sim.run(1.0)
    # roll it onto its back and shove it along the ground
    for body in sim.world.space.bodies:
        if body.body_type == pymunk.Body.DYNAMIC:
            body.position = (body.position.x, 2.4 - body.position.y)
            body.velocity = (6.0, 0.0)
    assert _watch(sim, Sparks(1), 0.5) > 0
