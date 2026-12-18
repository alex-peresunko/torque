"""The engine, played from a recording and re-pitched live with its revs.

``assets/sounds/engine.wav`` is a real engine: the starter cranking, the engine catching,
then a steady idle. A run plays it from the start; once the engine has caught, the idle part
loops (with a cross-fade at matching waveforms) and is resampled on the fly, so its pitch
rises and falls with the revs. Throttle load makes it louder and a little grittier.

pygame cannot change a sound's pitch, so the voice is rendered in short chunks
(:meth:`EngineVoice.render`) that the mixer queues back to back; everything is continuous
across chunks, so they join without clicks.
"""

from __future__ import annotations

import io
import math
import wave
from functools import cache
from importlib import resources

import numpy as np

_Array = np.ndarray

RECORDING_RATE = 22_050
CAUGHT_S = 0.95
"""Where in the recording the engine has caught (before it, the starter cranks)."""
LOOP_START = 80_860
LOOP_END = 186_232
"""The steady idle that repeats, in samples; its two ends match closely."""
FADE = 1_764
"""Cross-fade at the loop's join: the last FADE samples blend into those before LOOP_START."""

IDLE_RPM = 900.0
MAX_RPM = 2.6 * IDLE_RPM
"""Revs at full speed; the recording's pitch scales with revs / IDLE_RPM."""


@cache
def recording() -> _Array:
    """The engine recording as floats in [-1, 1]."""
    data = (resources.files("torque") / "assets" / "sounds" / "engine.wav").read_bytes()
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RECORDING_RATE)
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    samples: _Array = pcm.astype(np.float64) / 32_768.0
    return samples


class EngineVoice:
    def __init__(self, rate: int, *, start: bool = True) -> None:
        """``rate``: output samples per second. ``start=False`` begins already idling."""
        self.rate = rate
        self._source = recording()
        self._index = np.arange(len(self._source))
        self._head = 0.0 if start else float(LOOP_START)  # position in the recording
        self._rpm = IDLE_RPM
        self._target = IDLE_RPM
        self._load = 0.0
        self._gain = 0.75
        self._drive = 1.0

    @property
    def rpm(self) -> float:
        return self._rpm

    @property
    def running(self) -> bool:
        """True once the engine has caught (the starter is done)."""
        return self._head >= CAUGHT_S * RECORDING_RATE

    def set(self, revs: float, load: float) -> None:
        """Target revs as a fraction 0 (idle) to 1 (flat out), and throttle load 0..1."""
        self._target = IDLE_RPM + (MAX_RPM - IDLE_RPM) * max(0.0, min(1.0, revs))
        self._load = max(0.0, min(1.0, load))

    def render(self, n: int) -> _Array:
        """The next ``n`` samples at :attr:`rate`, in [-1, 1]."""
        steps = self._pitch(n) * (RECORDING_RATE / self.rate)
        positions = self._head + np.concatenate(([0.0], np.cumsum(steps[:-1])))
        out = self._read(positions)
        head = float(positions[-1] + steps[-1])
        if head >= LOOP_END:
            head -= LOOP_END - LOOP_START
        self._head = head

        # louder under load, with a little drive for grit; eased so it never jumps
        gain = 0.75 + 0.35 * self._load
        drive = 1.0 + 0.7 * self._load
        gains = np.linspace(self._gain, gain, n)
        drives = np.linspace(self._drive, drive, n)
        self._gain, self._drive = gain, drive
        shaped: _Array = np.tanh(out * gains * drives) / np.tanh(drives)
        return shaped

    def _pitch(self, n: int) -> _Array:
        """Playback speed for each sample: 1 while starting, then revs / idle, with inertia."""
        if not self.running:
            return np.ones(n)
        t = np.arange(1, n + 1) / self.rate
        tau = 0.12 if self._target > self._rpm else 0.35  # revving up is quicker than falling
        rpm = self._target + (self._rpm - self._target) * np.exp(-t / tau)
        self._rpm = float(rpm[-1])
        pitch: _Array = rpm / IDLE_RPM
        return pitch

    def _read(self, positions: _Array) -> _Array:
        """The recording at fractional ``positions``, wrapping the idle loop with a fade."""
        src, index = self._source, self._index
        loop = LOOP_END - LOOP_START
        p = np.where(positions >= LOOP_END, positions - loop, positions)
        value: _Array = np.interp(p, index, src)
        fading = p >= LOOP_END - FADE
        if fading.any():
            w = (p[fading] - (LOOP_END - FADE)) / FADE * (math.pi / 2)
            earlier = np.interp(p[fading] - loop, index, src)
            # equal power: the two takes are different moments of the engine, not one wave
            value[fading] = value[fading] * np.cos(w) + earlier * np.sin(w)
        return value
