"""Catches changes that make old runs replay differently without a new PHYSICS_VERSION.

When a test here fails after a change you meant to make: bump ``PHYSICS_VERSION`` in
``torque/domain/sharing.py``, then copy the new values from the failure into this file.
"""

import hashlib

import pytest

from torque.config import Config
from torque.domain.parts import DEFAULT_CATALOG
from torque.domain.persistence import load_builtin_designs
from torque.domain.sharing import PHYSICS_VERSION
from torque.physics.replay import replay

PINNED_VERSION = 2
NUMBERS = "63cc7207c3bbe003"
"""Digest of every tunable number a run depends on."""
RUNS = {1: 71.79, 7: 72.27, 42: 71.70}
"""Seed: metres the starter buggy covers in its first 12 s."""


def test_numbers_match_the_physics_version() -> None:
    cfg = Config()
    text = repr((cfg.rules, cfg.physics, cfg.terrain, DEFAULT_CATALOG))
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    assert (PHYSICS_VERSION, digest) == (PINNED_VERSION, NUMBERS)


@pytest.mark.parametrize("seed", RUNS)
def test_runs_match_the_physics_version(seed: int) -> None:
    buggy = next(d for d in load_builtin_designs() if d.name == "starter_buggy")
    result = replay(buggy, seed, [], Config(), max_time_s=12.0)
    assert PHYSICS_VERSION == PINNED_VERSION
    # the same slack as verification: floating point drifts a little between platforms
    assert result.distance_m == pytest.approx(RUNS[seed], abs=0.5)
