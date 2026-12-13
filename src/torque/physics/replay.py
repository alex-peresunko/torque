"""Re-run a recorded run: the same design, seed and inputs give the same result."""

from __future__ import annotations

from collections.abc import Sequence

from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.inputs import InputEvent
from torque.domain.parts import DEFAULT_CATALOG, Catalog
from torque.domain.sharing import Challenge
from torque.physics.session import RunResult, RunSession

MAX_REPLAY_S = 1800.0
"""Replays that have not ended by then are cut short (a run cannot really last this long)."""


class ReplayDriver:
    """Drives a :class:`RunSession` from a recorded input log, one step at a time.

    Used to verify shared results and to move a ghost vehicle alongside a live run."""

    def __init__(
        self,
        design: VehicleDesign,
        seed: int,
        inputs: Sequence[InputEvent],
        config: Config,
        catalog: Catalog = DEFAULT_CATALOG,
    ) -> None:
        self.session = RunSession(design, seed, config, catalog)
        self._events = sorted(inputs, key=lambda e: e.step)  # stable: keeps same-step order
        self._next = 0

    def step(self) -> None:
        session = self.session
        if session.is_over:
            return
        events = self._events
        while self._next < len(events) and events[self._next].step <= session.steps:
            session.apply(events[self._next])
            self._next += 1
        session.step()


def replay(
    design: VehicleDesign,
    seed: int,
    inputs: Sequence[InputEvent],
    config: Config,
    catalog: Catalog = DEFAULT_CATALOG,
    *,
    max_time_s: float = MAX_REPLAY_S,
) -> RunResult:
    """Simulate a recorded run to its end and return the result."""
    driver = ReplayDriver(design, seed, inputs, config, catalog)
    session = driver.session
    max_steps = round(max_time_s / session.world.dt)
    while not session.is_over and session.steps < max_steps:
        driver.step()
    if session.result is None:
        session.abort()
    assert session.result is not None
    return session.result


VERIFY_TOLERANCE_M = 0.5
VERIFY_TOLERANCE_FRACTION = 0.01
"""Replays on another OS or CPU may drift a little (floating point), so allow some slack."""


def verify(challenge: Challenge, config: Config, catalog: Catalog = DEFAULT_CATALOG) -> bool:
    """Replay a challenge and check it really reaches the distance it claims.

    Raises :class:`~torque.physics.session.InvalidDesignError` if its vehicle breaks the rules."""
    result = replay(challenge.design, challenge.seed, challenge.inputs, config, catalog)
    slack = max(VERIFY_TOLERANCE_M, VERIFY_TOLERANCE_FRACTION * challenge.distance_m)
    return abs(result.distance_m - challenge.distance_m) <= slack
