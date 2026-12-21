"""Plays the synthesised sound set through pygame's mixer.

If the mixer cannot start (no audio device, CI), :class:`Audio` stays silent but keeps the
same interface, so scenes never need to check.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from functools import cache

import numpy as np
import pygame

from torque.config import AudioConfig
from torque.game.audio import synth

_ONE_SHOT_CHANNELS = 16
STREAMS = ("engine",)
"""Sounds rendered live in chunks (see :meth:`Audio.stream`)."""
CHUNK = 1024
"""Samples per streamed chunk (~46 ms at 22 kHz): one plays while the next waits."""

Render = Callable[[int], np.ndarray]


class Audio:
    def __init__(self, config: AudioConfig) -> None:
        self.config = config
        self.muted = not config.enabled
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._loops: dict[str, pygame.mixer.Channel] = {}
        self._levels: dict[str, float] = {}
        self._streams: dict[str, pygame.mixer.Channel] = {}
        self._stream_levels: dict[str, float] = {}
        self._runs_out: dict[str, float] = {}
        """When each stream's submitted audio should end (perf_counter seconds)."""
        self._format = (synth.RATE, 1)
        self.available = self._start()

    def _start(self) -> bool:
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=synth.RATE, size=-16, channels=1, buffer=512)
        except pygame.error:
            return False
        init = pygame.mixer.get_init()
        if init is None:
            return False
        freq, _size, channels = init
        self._format = (freq, channels)
        reserved = len(synth.LOOPS) + len(STREAMS)
        pygame.mixer.set_num_channels(reserved + _ONE_SHOT_CHANNELS)
        pygame.mixer.set_reserved(reserved)
        for name in synth.ONE_SHOTS:
            self._sounds[name] = pygame.mixer.Sound(buffer=_pcm(name, freq, channels))
        for index, name in enumerate(synth.LOOPS):
            self._sounds[name] = pygame.mixer.Sound(buffer=_pcm(name, freq, channels))
            self._loops[name] = pygame.mixer.Channel(index)
            self._levels[name] = 0.0
        for index, name in enumerate(STREAMS, start=len(synth.LOOPS)):
            self._streams[name] = pygame.mixer.Channel(index)
            self._stream_levels[name] = 0.0
        return True

    # ---- control -------------------------------------------------------------------------

    @property
    def rate(self) -> int:
        """Samples per second the device plays (what streamed sounds must be rendered at)."""
        return self._format[0]

    @property
    def level(self) -> float:
        """The master volume the player chose, muted or not."""
        return self.config.volume

    def set_volume(self, level: float) -> None:
        """Change the master volume (0..1), including for sounds already looping."""
        self.config = replace(self.config, volume=max(0.0, min(1.0, level)))
        self._reapply()

    @property
    def volume(self) -> float:
        """What is heard: the master volume, or 0 when muted."""
        return 0.0 if self.muted else self.config.volume

    def toggle_mute(self) -> bool:
        """Switch sound off or on. Returns True if sound is now on."""
        self.muted = not self.muted
        self._reapply()
        return not self.muted

    def _reapply(self) -> None:
        for name, level in self._levels.items():
            self._apply_loop(name, level)
        for name, level in self._stream_levels.items():
            self._streams[name].set_volume(level * self.volume)

    def play(self, name: str, volume: float = 1.0) -> None:
        """Play a one-shot sound at ``volume`` (0..1, times the master volume)."""
        sound = self._sounds.get(name)
        if sound is None or self.volume <= 0.0 or volume <= 0.0:
            return
        channel = sound.play()
        if channel is not None:
            channel.set_volume(min(1.0, volume) * self.volume)

    def set_loop(self, name: str, level: float) -> None:
        """Set how loud a looping sound is (0 silences it; it keeps its place in the loop)."""
        if name not in self._loops:
            return
        level = max(0.0, min(1.0, level))
        self._levels[name] = level
        self._apply_loop(name, level)

    def stream(self, name: str, render: Render, level: float) -> None:
        """Keep the live sound ``name`` playing at ``level``: call once a frame. Whenever its
        channel has no chunk waiting, ``render(CHUNK)`` makes the next one (floats in
        [-1, 1] at :attr:`rate`), queued to follow the current one without a gap."""
        channel = self._streams.get(name)
        if channel is None:
            return
        level = max(0.0, min(1.0, level))
        self._stream_levels[name] = level
        channel.set_volume(level * self.volume)
        now = time.perf_counter()
        if not channel.get_busy():
            if now < self._runs_out.get(name, 0.0) - 0.01:
                # not silent: pygame is handing over to the queued chunk on the audio
                # thread (it waits for Python's lock). Restarting now would cut it off.
                return
            # (re)starting: a longer first chunk covers a slow frame, like a run's first
            channel.play(self._chunk(render, CHUNK * 4))
            channel.queue(self._chunk(render, CHUNK))
            self._runs_out[name] = now + CHUNK * 5 / self.rate
        elif channel.get_queue() is None:
            channel.queue(self._chunk(render, CHUNK))
            self._runs_out[name] = max(self._runs_out.get(name, now), now) + CHUNK / self.rate

    def stop_loops(self) -> None:
        """Silence every looping and streamed sound."""
        for name, channel in self._loops.items():
            channel.stop()
            self._levels[name] = 0.0
        for name, channel in self._streams.items():
            channel.stop()
            self._stream_levels[name] = 0.0
            self._runs_out[name] = 0.0

    def _chunk(self, render: Render, n: int) -> pygame.mixer.Sound:
        samples = np.clip(render(n), -1.0, 1.0)
        pcm = (samples * 32_000).astype(np.int16)
        channels = self._format[1]
        if channels > 1:
            pcm = np.repeat(pcm, channels)
        return pygame.mixer.Sound(buffer=pcm.tobytes())

    def _apply_loop(self, name: str, level: float) -> None:
        channel = self._loops[name]
        if level <= 0.0:
            channel.set_volume(0.0)
            return
        if not channel.get_busy():
            channel.play(self._sounds[name], loops=-1)
        channel.set_volume(level * self.volume)


@cache
def _pcm(name: str, freq: int, channels: int) -> bytes:
    """Synthesise a sound once per process, resampled and widened to the device's format."""
    make = synth.ONE_SHOTS.get(name) or synth.LOOPS[name]
    signal = make()
    if freq != synth.RATE:
        step = synth.RATE / freq
        signal = [
            signal[min(len(signal) - 1, int(i * step))] for i in range(int(len(signal) / step))
        ]
    pcm = synth.to_pcm16(signal)
    if channels > 1:
        frame = 2
        pcm = b"".join(pcm[i : i + frame] * channels for i in range(0, len(pcm), frame))
    return pcm
