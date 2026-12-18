import pymunk

from tests.factories import make_buggy
from tests.integration.sim import Sim, make_sim
from torque.physics.tricks import Trick, TrickKind, TrickTracker


def _launch(sim: Sim, spin: float) -> list[Trick]:
    """Throw the whole vehicle up and forward, turning as one at ``spin`` rad/s."""
    bodies = [b for b in sim.world.space.bodies if b.body_type == pymunk.Body.DYNAMIC]
    mass = sum(b.mass for b in bodies)
    com = sum((b.position * b.mass for b in bodies), pymunk.Vec2d(0, 0)) / mass
    for b in bodies:
        r = b.position - com
        b.velocity = pymunk.Vec2d(3, 12) + pymunk.Vec2d(-r.y, r.x) * spin
        b.angular_velocity = spin
    tracker = TrickTracker(sim.vehicle)
    out: list[Trick] = []
    for _ in range(round(4.0 / sim.world.dt)):
        sim.run(sim.world.dt)
        out += tracker.step(sim.world.dt)
    return out


def test_a_thrown_buggy_scores_big_air() -> None:
    sim = make_sim(make_buggy())
    sim.run(1.0)
    kinds = [t.kind for t in _launch(sim, 0.0)]
    assert kinds == [TrickKind.AIR]


def test_a_spinning_buggy_scores_a_backflip() -> None:
    sim = make_sim(make_buggy())
    sim.run(1.0)
    kinds = [t.kind for t in _launch(sim, 2.6)]
    assert TrickKind.BACKFLIP in kinds


def test_resting_on_the_ground_scores_nothing() -> None:
    sim = make_sim(make_buggy())
    tracker = TrickTracker(sim.vehicle)
    out: list[Trick] = []
    for _ in range(round(3.0 / sim.world.dt)):
        sim.run(sim.world.dt)
        out += tracker.step(sim.world.dt)
    assert out == []
