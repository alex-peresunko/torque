"""The build panel's beam line, and how squeezed beams are drawn."""

import pytest

from tests.factories import make_buggy
from torque.domain.design import LinkKind, VehicleDesign
from torque.domain.parts import DEFAULT_CATALOG
from torque.game.render.parts import _bowed
from torque.game.scenes.build_scene import beam_row


def test_short_beams_need_no_line() -> None:
    d = VehicleDesign(name="short")
    a, b = d.add_node(0.0, 1.0), d.add_node(2.0, 1.0)
    d.connect(a.id, b.id, LinkKind.BEAM)
    assert beam_row(d, DEFAULT_CATALOG) == []


def test_the_longest_beam_shows_its_folding_load() -> None:
    assert beam_row(make_buggy(), DEFAULT_CATALOG) == [("Longest beam", "3.0 m, folds at 2.2 kN")]


def test_a_bowed_beam_keeps_its_ends_and_bends_in_the_middle() -> None:
    points = _bowed((0.0, 0.0), (100.0, 0.0), 8.0, 10)
    assert points[0] == (0.0, 0.0)
    assert points[-1] == pytest.approx((100.0, 0.0))
    assert points[5] == pytest.approx((50.0, -8.0))
