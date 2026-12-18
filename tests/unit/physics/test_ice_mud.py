"""Ice Fields and Bogs: where their ice and mud lie, and how little grip they leave."""

import random

import pytest

from torque.config import TerrainConfig
from torque.physics.terrain import FeatureKind, TerrainGenerator, ZoneKind
from torque.physics.terrain.features import ice, mud
from torque.physics.terrain.pools import MUD_FREEBOARD_M
from torque.physics.terrain.zones import FIRST_CYCLE, Zone

CFG = TerrainConfig()


def _first(gen: TerrainGenerator, kind: ZoneKind) -> Zone:
    return next(z for i in range(1, 40) if (z := gen.plan.zone(i)).kind is kind)


def test_both_zones_are_in_the_first_cycle() -> None:
    assert ZoneKind.ICE in FIRST_CYCLE
    assert ZoneKind.BOG in FIRST_CYCLE


def test_an_ice_sheet_is_flat() -> None:
    sheet = ice(random.Random(1), 50.0, 1.5)
    assert sheet.kind is FeatureKind.ICE
    assert all(h == 0.0 for _, h in sheet.knots)
    assert sheet.end - sheet.start > 10.0


@pytest.mark.parametrize("severity", [1.0, 2.0, 3.0])
def test_a_mud_pit_is_shallow(severity: float) -> None:
    pit = mud(random.Random(4), 50.0, severity)
    assert pit.kind is FeatureKind.MUD
    assert -1.0 <= min(h for _, h in pit.knots) <= -0.45


@pytest.mark.parametrize("seed", [1, 7, 23])
def test_ice_is_slippery_and_the_gaps_between_sheets_grip(seed: int) -> None:
    gen = TerrainGenerator(seed, CFG)
    zone = _first(gen, ZoneKind.ICE)
    sheets = [f for f in zone.features if f.kind is FeatureKind.ICE]
    assert len(sheets) >= 2
    for sheet in sheets:
        assert gen.friction_at((sheet.start + sheet.end) / 2) == CFG.ice_friction
    gap = (sheets[0].end + sheets[1].start) / 2
    assert gen.friction_at(gap) == CFG.friction


@pytest.mark.parametrize("seed", [1, 7, 23])
def test_mud_fills_each_pit_to_the_brim(seed: int) -> None:
    gen = TerrainGenerator(seed, CFG)
    zone = _first(gen, ZoneKind.BOG)
    pools = gen.pools_between(zone.start, zone.end)
    assert pools and all(p.mud for p in pools)
    for p in pools:
        assert min(gen.height(p.start), gen.height(p.end)) == pytest.approx(
            p.level + MUD_FREEBOARD_M
        )
        middle = (p.start + p.end) / 2
        assert gen.height(middle) < p.level - 0.2
        assert gen.friction_at(middle) == CFG.mud_friction
    river = _first(gen, ZoneKind.RIVER)
    assert not any(p.mud for p in gen.pools_between(river.start, river.end))
