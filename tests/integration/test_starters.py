"""Every starter vehicle must be worth learning from: it gets well into the track."""

import pytest

from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.persistence import load_builtin_designs
from torque.physics.replay import replay


@pytest.mark.parametrize("design", load_builtin_designs(), ids=lambda d: d.name)
def test_starters_drive_far_without_any_input(design: VehicleDesign) -> None:
    result = replay(design, 1, [], Config())
    assert result.distance_m > 250.0
