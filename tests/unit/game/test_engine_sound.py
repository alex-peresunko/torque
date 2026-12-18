"""The engine voice: starts with the recording's starter, loops its idle without a seam, and
re-pitches with the revs."""

import numpy as np

from torque.game.audio.engine import (
    CAUGHT_S,
    IDLE_RPM,
    LOOP_END,
    LOOP_START,
    MAX_RPM,
    RECORDING_RATE,
    EngineVoice,
    recording,
)

RATE = 22_050
CHUNK = 1024


def _run(voice: EngineVoice, seconds: float, revs: float, load: float) -> np.ndarray:
    chunks = []
    for _ in range(round(seconds * RATE / CHUNK)):
        voice.set(revs, load)
        chunks.append(voice.render(CHUNK))
    return np.concatenate(chunks)


def _pitch(x: np.ndarray, rate: int) -> float:
    """Zero crossings per second: for the same sound played faster, it scales exactly."""
    signs = np.signbit(x - x.mean())
    return float(np.count_nonzero(signs[1:] != signs[:-1])) / (len(x) / rate)


def test_the_recording_is_a_start_then_an_idle_long_enough_to_loop() -> None:
    sound = recording()
    assert np.abs(sound).max() <= 1.0
    assert len(sound) >= LOOP_END
    cranking = sound[: int(0.8 * RECORDING_RATE)]
    idle = sound[LOOP_START:LOOP_END]
    assert np.sqrt((cranking**2).mean()) < 0.5 * np.sqrt((idle**2).mean())


def test_the_engine_cranks_catches_and_keeps_idling() -> None:
    voice = EngineVoice(RATE)
    assert not voice.running
    _run(voice, CAUGHT_S + 0.1, 0.0, 0.0)
    assert voice.running
    idle = _run(voice, 12.0, 0.0, 0.0)  # longer than the loop: it must wrap
    windows = idle[: len(idle) // 4800 * 4800].reshape(-1, 4800)
    loudness = np.sqrt((windows**2).mean(axis=1))
    assert loudness.min() > 0.4 * np.median(loudness)  # no drop-out at the loop's join


def test_revs_raise_the_pitch_in_proportion() -> None:
    voice = EngineVoice(RATE, start=False)
    idle = _run(voice, 3.0, 0.0, 0.0)
    _run(voice, 1.5, 0.5, 0.0)
    revving = _run(voice, 3.0, 0.5, 0.0)
    expected = (IDLE_RPM + (MAX_RPM - IDLE_RPM) * 0.5) / IDLE_RPM
    assert abs(_pitch(revving, RATE) / _pitch(idle, RATE) - expected) < 0.1


def test_load_makes_it_louder() -> None:
    light = _run(EngineVoice(RATE, start=False), 3.0, 0.3, 0.0)
    pulling = _run(EngineVoice(RATE, start=False), 3.0, 0.3, 1.0)
    assert np.sqrt((pulling**2).mean()) > 1.2 * np.sqrt((light**2).mean())


def test_output_at_another_device_rate_keeps_the_pitch() -> None:
    a = _run(EngineVoice(RATE, start=False), 3.0, 0.0, 0.0)
    voice = EngineVoice(44_100, start=False)
    b = np.concatenate([voice.render(2048) for _ in range(round(3.0 * 44_100 / 2048))])
    assert abs(_pitch(b, 44_100) / _pitch(a, RATE) - 1.0) < 0.05


def test_output_is_bounded_and_chunks_join_without_clicks() -> None:
    voice = EngineVoice(RATE)
    signal = np.concatenate(
        [
            _run(voice, 2.0, 0.0, 0.0),
            _run(voice, 2.0, 1.0, 1.0),
            _run(voice, 6.0, 0.2, 0.3),
        ]
    )
    assert np.isfinite(signal).all()
    assert np.abs(signal).max() <= 1.0
    steps = np.abs(np.diff(signal))
    joins = steps[CHUNK - 1 :: CHUNK]
    assert joins.max() <= np.quantile(steps, 0.9995)
