"""Every zone has its own light, and it fades smoothly into the next one's."""

from torque.config import TerrainConfig
from torque.game.render.moods import MOODS, lit, mood_at
from torque.physics.terrain import TerrainGenerator, ZoneKind


def test_every_zone_has_a_mood_with_the_sun_on_the_right() -> None:
    assert set(MOODS) == set(ZoneKind)
    for mood in MOODS.values():
        assert 0.5 < mood.sun_x < 1.0  # painted highlights assume it
        assert min(mood.light) >= 100  # never too dark to drive


def test_a_zone_has_its_own_mood_in_the_middle() -> None:
    gen = TerrainGenerator(7, TerrainConfig())
    zone = gen.plan.zone(2)
    assert mood_at(gen, (zone.start + zone.end) / 2) is MOODS[zone.kind]


def test_light_never_jumps_along_the_track() -> None:
    gen = TerrainGenerator(7, TerrainConfig())
    x, step = 0.0, 0.25
    before = mood_at(gen, x)
    while x < 900.0:
        x += step
        now = mood_at(gen, x)
        for a, b in ((before.zenith, now.zenith), (before.light, now.light)):
            assert max(abs(p - q) for p, q in zip(a, b, strict=True)) <= 14
        assert abs(before.sun_y - now.sun_y) < 0.03
        before = now


def test_light_tints_a_colour() -> None:
    assert lit((200, 100, 50), (255, 255, 255)) == (200, 100, 50)
    assert lit((200, 100, 50), (255, 127, 0)) == (200, 49, 0)
