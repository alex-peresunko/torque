"""Plays the synthesised sound set through pygame's mixer.

If the mixer cannot start (no audio device, CI), :class:`Audio` stays silent but keeps the
same interface, so scenes never need to check.
"""

from __future__ import annotations

from functools import cache

import pygame

from torque.config import AudioConfig
from torque.game.audio import synth

_ONE_SHOT_CHANNELS = 16


class Audio:
    def __init__(self, config: AudioConfig) -> None:
        self.config = config
        self.muted = not config.enabled
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._loops: dict[str, pygame.mixer.Channel] = {}
        self._levels: dict[str, float] = {}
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
        pygame.mixer.set_num_channels(len(synth.LOOPS) + _ONE_SHOT_CHANNELS)
        pygame.mixer.set_reserved(len(synth.LOOPS))
        for name in synth.ONE_SHOTS:
            self._sounds[name] = pygame.mixer.Sound(buffer=_pcm(name, freq, channels))
        for index, name in enumerate(synth.LOOPS):
            self._sounds[name] = pygame.mixer.Sound(buffer=_pcm(name, freq, channels))
            self._loops[name] = pygame.mixer.Channel(index)
            self._levels[name] = 0.0
        return True

    # ---- control -------------------------------------------------------------------------

    @property
    def volume(self) -> float:
        return 0.0 if self.muted else self.config.volume

    def toggle_mute(self) -> bool:
        """Switch sound off or on. Returns True if sound is now on."""
        self.muted = not self.muted
        for name, level in self._levels.items():
            self._apply_loop(name, level)
        return not self.muted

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

    def stop_loops(self) -> None:
        for name, channel in self._loops.items():
            channel.stop()
            self._levels[name] = 0.0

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
