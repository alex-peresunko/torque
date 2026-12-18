from torque.game.render.hud import TrickPopup, trick_popup, trick_summary
from torque.physics.tricks import Trick, TrickKind, TrickStats


def test_a_flip_leads_and_its_air_becomes_the_detail() -> None:
    popup = trick_popup([Trick(TrickKind.AIR, 1.7), Trick(TrickKind.BACKFLIP, 1)])
    assert popup == TrickPopup("BACKFLIP", "1.7 s air")


def test_big_air_and_double_flips_are_named() -> None:
    assert trick_popup([Trick(TrickKind.AIR, 2.4)]).title == "HUGE AIR"
    assert trick_popup([Trick(TrickKind.FRONTFLIP, 2)]).title == "DOUBLE FRONTFLIP"
    assert trick_popup([Trick(TrickKind.WHEELIE, 7.6)]) == TrickPopup("WHEELIE", "8 m")


def test_summary_lists_only_what_happened() -> None:
    assert trick_summary(TrickStats()) is None
    line = trick_summary(TrickStats(best_air_s=1.2, flips=1, count=2))
    assert line == "Tricks:  1.2 s air  ·  1 flip"
