import itertools
import math

import pytest

from torque.game.audio import synth
from torque.game.audio.run_sounds import _crossfade


@pytest.mark.parametrize("name", [*synth.ONE_SHOTS, *synth.LOOPS])
def test_every_sound_is_finite_bounded_and_audible(name: str) -> None:
    make = synth.ONE_SHOTS.get(name) or synth.LOOPS[name]
    signal = make()
    assert len(signal) > synth.RATE // 100
    assert all(math.isfinite(x) and -1.0 <= x <= 1.0 for x in signal)
    assert max(abs(x) for x in signal) > 0.3


@pytest.mark.parametrize("name", list(synth.LOOPS))
def test_loops_join_without_a_click(name: str) -> None:
    signal = synth.LOOPS[name]()
    largest_step = max(abs(b - a) for a, b in itertools.pairwise(signal))
    assert abs(signal[0] - signal[-1]) <= largest_step * 1.05


def test_one_shots_fade_out() -> None:
    for name, make in synth.ONE_SHOTS.items():
        tail = make()[-50:]
        assert max(abs(x) for x in tail) < 0.05, name


def test_pcm16_is_two_bytes_per_sample() -> None:
    assert len(synth.to_pcm16([0.0, 0.5, -1.0, 2.0])) == 8


def test_sweep_and_filters_behave() -> None:
    swept = synth.tone((100, 1_000), 0.5)
    crossings_first = sum(1 for a, b in itertools.pairwise(swept[:1000]) if a <= 0 < b)
    crossings_last = sum(1 for a, b in itertools.pairwise(swept[-1000:]) if a <= 0 < b)
    assert crossings_last > crossings_first * 4
    hiss = synth.noise(0.2, 1)
    low = synth.lowpass(hiss, 200)
    assert sum(abs(x) for x in low) < sum(abs(x) for x in hiss) / 3


def test_engine_crossfade_is_equal_power_and_ordered() -> None:
    assert _crossfade(0.0, 4) == pytest.approx([1.0, 0.0, 0.0, 0.0])
    assert _crossfade(1.0, 4) == pytest.approx([0.0, 0.0, 0.0, 1.0])
    for p in (0.1, 0.4, 0.5, 0.77):
        gains = _crossfade(p, 4)
        assert sum(g * g for g in gains) == pytest.approx(1.0)
    assert _crossfade(0.5, 4)[1] > 0 and _crossfade(0.5, 4)[2] > 0


def test_engine_is_pulsed_not_a_steady_tone() -> None:
    signal = synth.engine(42)
    # loudness in 5 ms windows swings a lot: separate exhaust pulses
    w = synth.RATE // 200
    energy = [sum(abs(x) for x in signal[i : i + w]) for i in range(0, len(signal) - w, w)]
    mean = sum(energy) / len(energy)
    assert max(energy) > 1.5 * mean
    assert min(energy) < 0.5 * mean
