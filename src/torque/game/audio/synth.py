"""Procedural sound effects, synthesised in pure Python (no pygame, no sample files).

Every sound is a list of floats in [-1, 1] at :data:`RATE` Hz, built from a few
primitives: oscillators with pitch sweeps, seeded noise, one-pole filters and
envelopes. :func:`to_pcm16` turns one into bytes the mixer can play. Loops are
built so that their end flows into their start without a click.
"""

from __future__ import annotations

import math
import random
from array import array
from collections.abc import Callable, Sequence

RATE = 22_050
Signal = list[float]
Wave = Callable[[float], float]
"""A waveform over one cycle: phase in [0, 1) to amplitude in [-1, 1]."""


# ---- waveforms -----------------------------------------------------------------------------


def sine(phase: float) -> float:
    return math.sin(math.tau * phase)


def saw(phase: float) -> float:
    return 2.0 * phase - 1.0


def square(phase: float) -> float:
    return 1.0 if phase < 0.5 else -1.0


def triangle(phase: float) -> float:
    return 4.0 * abs(phase - 0.5) - 1.0


# ---- primitives ----------------------------------------------------------------------------


def samples(duration: float) -> int:
    return max(1, round(duration * RATE))


def tone(
    freq: float | tuple[float, float],
    duration: float,
    wave: Wave = sine,
    *,
    curve: float = 1.0,
) -> Signal:
    """An oscillator; ``freq`` may be a ``(start, end)`` sweep, shaped by ``curve``."""
    f0, f1 = freq if isinstance(freq, tuple) else (freq, freq)
    n = samples(duration)
    out: Signal = []
    phase = 0.0
    for i in range(n):
        t = (i / (n - 1)) ** curve if n > 1 else 0.0
        out.append(wave(phase))
        phase = (phase + (f0 + (f1 - f0) * t) / RATE) % 1.0
    return out


def noise(duration: float, seed: int = 0) -> Signal:
    rng = random.Random(seed)
    return [rng.uniform(-1.0, 1.0) for _ in range(samples(duration))]


def lowpass(signal: Sequence[float], cutoff: float | tuple[float, float]) -> Signal:
    """One-pole low-pass; ``cutoff`` (Hz) may sweep ``(start, end)`` over the signal."""
    c0, c1 = cutoff if isinstance(cutoff, tuple) else (cutoff, cutoff)
    n = len(signal)
    out: Signal = []
    y = 0.0
    for i, x in enumerate(signal):
        c = c0 + (c1 - c0) * (i / max(1, n - 1))
        a = 1.0 - math.exp(-math.tau * c / RATE)
        y += a * (x - y)
        out.append(y)
    return out


def highpass(signal: Sequence[float], cutoff: float) -> Signal:
    low = lowpass(signal, cutoff)
    return [x - y for x, y in zip(signal, low, strict=True)]


def envelope(signal: Sequence[float], attack: float, decay: float, *, power: float = 1.0) -> Signal:
    """Linear attack over ``attack`` s, then an exponential-ish decay to silence at the end.

    ``decay`` is the time constant of the fall (seconds); ``power`` > 1 makes the tail fade
    faster still.
    """
    n = len(signal)
    a_n = max(1, samples(attack))
    out: Signal = []
    for i, x in enumerate(signal):
        t = i / RATE
        gain = min(1.0, (i + 1) / a_n)
        if i >= a_n:
            gain = math.exp(-(t - attack) / max(decay, 1e-4))
        gain *= (1.0 - i / n) ** power
        out.append(x * gain)
    return out


def mix(*parts: tuple[Sequence[float], float], offset: Sequence[float] = ()) -> Signal:
    """Sum ``(signal, gain)`` pairs; ``offset`` optionally delays each one (seconds)."""
    delays = [samples(d) if d else 0 for d in offset] or [0] * len(parts)
    delays += [0] * (len(parts) - len(delays))
    length = max(len(s) + d for (s, _), d in zip(parts, delays, strict=True))
    out = [0.0] * length
    for (signal, gain), start in zip(parts, delays, strict=True):
        for i, x in enumerate(signal):
            out[start + i] += x * gain
    return out


def normalise(signal: Sequence[float], peak: float = 0.9) -> Signal:
    top = max((abs(x) for x in signal), default=0.0)
    if top <= 0.0:
        return list(signal)
    k = peak / top
    return [x * k for x in signal]


def seamless(signal: Sequence[float], fade: float = 0.05) -> Signal:
    """Make a loop: cross-fade the last ``fade`` seconds into the start, then drop them."""
    n = samples(fade)
    body = list(signal[:-n])
    tail = signal[-n:]
    for i in range(n):
        w = i / n
        body[i] = body[i] * w + tail[i] * (1.0 - w)
    return body


def to_pcm16(signal: Sequence[float]) -> bytes:
    pcm = array("h", (round(max(-1.0, min(1.0, x)) * 32_000) for x in signal))
    return pcm.tobytes()


def _bell(freqs: Sequence[float], duration: float, decay: float) -> Signal:
    """Inharmonic partials with falling amplitude: metal, glass, chimes."""
    parts = [
        (envelope(tone(f, duration), 0.002, decay / (1 + 0.6 * k)), 1.0 / (1 + k))
        for k, f in enumerate(freqs)
    ]
    return mix(*parts)


# ---- the sound set -------------------------------------------------------------------------


def ui_click() -> Signal:
    tick = envelope(tone(1_900, 0.03, triangle), 0.001, 0.008)
    return normalise(mix((tick, 1.0), (envelope(noise(0.01, 1), 0.0005, 0.002), 0.3)), 0.5)


def ui_select() -> Signal:
    a = envelope(tone(660, 0.05), 0.003, 0.03)
    b = envelope(tone(990, 0.07), 0.003, 0.04)
    return normalise(mix((a, 1.0), (b, 1.0), offset=(0.0, 0.045)), 0.45)


def place() -> Signal:
    body = envelope(tone((240, 110), 0.11, triangle, curve=0.5), 0.002, 0.04)
    knock = envelope(lowpass(noise(0.03, 2), 2_500), 0.0005, 0.006)
    return normalise(mix((body, 1.0), (knock, 0.6)), 0.7)


def remove() -> Signal:
    sweep = envelope(tone((520, 150), 0.12, square, curve=0.7), 0.002, 0.05)
    return normalise(lowpass(sweep, 1_800), 0.45)


def error() -> Signal:
    buzz = lowpass(tone(150, 0.09, square), 900)
    beep = envelope(buzz, 0.004, 0.08)
    return normalise(mix((beep, 1.0), (beep, 1.0), offset=(0.0, 0.11)), 0.45)


def confirm() -> Signal:
    notes = [523.25, 659.25, 783.99]
    parts = [(envelope(tone(f, 0.3, triangle), 0.004, 0.12), 1.0) for f in notes]
    return normalise(mix(*parts, offset=(0.0, 0.07, 0.14)), 0.5)


def run_start() -> Signal:
    rev = mix(
        (tone((55, 140), 0.55, saw, curve=0.6), 1.0),
        (tone((110, 280), 0.55, saw, curve=0.6), 0.4),
    )
    return normalise(envelope(lowpass(rev, (500, 1_600)), 0.05, 0.25), 0.7)


def resonate(signal: Sequence[float], freq: float, bandwidth: float) -> Signal:
    """Two-pole resonator: rings at ``freq`` Hz, ``bandwidth`` Hz wide (a pipe or a cavity)."""
    r = math.exp(-math.pi * bandwidth / RATE)
    c1 = 2.0 * r * math.cos(math.tau * freq / RATE)
    c2 = -r * r
    gain = 1.0 - r
    out: Signal = []
    y1 = y2 = 0.0
    for x in signal:
        y = gain * x + c1 * y1 + c2 * y2
        out.append(y)
        y1, y2 = y, y1
    return out


def thrust_loop() -> Signal:
    roar = lowpass(noise(1.1, 3), 700)
    hiss = highpass(lowpass(noise(1.1, 4), 5_000), 1_500)
    crackle = [x if abs(x) > 0.97 else 0.0 for x in noise(1.1, 5)]
    body = mix((roar, 1.0), (hiss, 0.25), (lowpass(crackle, 3_000), 0.8))
    return normalise(seamless(body, 0.1), 0.8)


def wind_loop() -> Signal:
    """A hollow rush of air that swells and fades: band-passed noise with a slow wobble."""
    duration = 2.4
    body = resonate(lowpass(noise(duration, 11), 1_400), 420.0, 380.0)
    howl = resonate(noise(duration, 12), 900.0, 120.0)
    n = len(body)
    out: Signal = []
    for i in range(n):
        t = i / RATE
        swell = 0.75 + 0.25 * sine((t / duration * 2.0) % 1.0)
        out.append((body[i] + 0.35 * howl[i]) * swell)
    return normalise(seamless(out, 0.3), 0.7)


def whir_loop() -> Signal:
    n = RATE // 2
    out: Signal = []
    for i in range(n):
        t = i / RATE
        wob = 0.8 + 0.2 * sine((12 * t) % 1.0)
        out.append((square((220 * t) % 1.0) * 0.5 + sine((440 * t) % 1.0) * 0.5) * wob)
    return normalise(lowpass(out + out, 1_200)[n:], 0.6)


def clunk() -> Signal:
    metal = _bell([310, 465, 820, 1_290], 0.25, 0.05)
    knock = envelope(lowpass(noise(0.04, 6), 1_500), 0.0005, 0.01)
    return normalise(mix((metal, 1.0), (knock, 1.2)), 0.6)


def thud(seed: int = 7) -> Signal:
    body = envelope(tone((95, 45), 0.25, curve=0.6), 0.002, 0.06)
    dirt = envelope(lowpass(noise(0.2, seed), 600), 0.001, 0.035)
    return normalise(mix((body, 1.0), (dirt, 0.9)), 0.9)


def slam() -> Signal:
    """A heavy landing: a deep boom with the frame rattling after it."""
    boom = envelope(tone((70, 32), 0.55, curve=0.5), 0.002, 0.16)
    punch = envelope(lowpass(noise(0.3, 14), 900), 0.001, 0.05)
    rattle = envelope(_bell([240, 395, 610, 870], 0.35, 0.06), 0.004, 0.1)
    return normalise(mix((boom, 1.0), (punch, 0.8), (rattle, 0.3), offset=(0, 0, 0.03)), 0.95)


def snap() -> Signal:
    crack = envelope(highpass(noise(0.05, 8), 2_000), 0.0005, 0.008)
    ping = _bell([1_180, 1_760, 2_610, 3_420], 0.45, 0.09)
    return normalise(mix((crack, 1.6), (ping, 0.6)), 0.85)


def clank() -> Signal:
    metal = _bell([380, 610, 940, 1_430], 0.5, 0.11)
    return normalise(mix((metal, 0.8), (thud(9), 0.8)), 0.85)


def crash() -> Signal:
    burst = envelope(lowpass(noise(0.9, 10), (3_000, 300)), 0.002, 0.18)
    low = envelope(tone((80, 35), 0.6), 0.003, 0.15)
    debris = _bell([520, 790, 1_270], 0.5, 0.08)
    return normalise(mix((burst, 1.0), (low, 1.0), (debris, 0.4), offset=(0, 0, 0.06)), 0.95)


def thunder() -> Signal:
    """A lightning strike close by: a sharp crack, then a long rolling rumble."""
    crack = envelope(highpass(noise(0.12, 21), 1_800), 0.0005, 0.03)
    snap_ = envelope(lowpass(noise(0.25, 22), 4_000), 0.001, 0.05)
    rumble = envelope(lowpass(noise(2.2, 23), (900, 120)), 0.02, 0.7, power=1.4)
    boom = envelope(tone((60, 28), 1.4, curve=0.5), 0.01, 0.45)
    return normalise(
        mix((crack, 1.4), (snap_, 1.0), (rumble, 1.1), (boom, 0.8), offset=(0, 0.005, 0.06, 0.04)),
        0.95,
    )


def pop() -> Signal:
    """A balloon bursting: a short bright bang."""
    bang = envelope(lowpass(noise(0.08, 31), 6_000), 0.0003, 0.012)
    body = envelope(tone((240, 110), 0.08), 0.0005, 0.02)
    return normalise(mix((bang, 1.2), (body, 0.5)), 0.85)


def caw() -> Signal:
    """A bird's harsh call: two rasping squawks."""

    def squawk(seed: int, length: float) -> Signal:
        voice = tone((820, 560), length, saw, curve=0.7)
        rasp = lowpass(noise(length, seed), 2_400)
        body = [v * (0.6 + 0.4 * r) for v, r in zip(voice, rasp, strict=False)]
        return envelope(resonate(body, 1_300, 500), 0.01, length * 0.4)

    return normalise(mix((squawk(41, 0.16), 1.0), (squawk(42, 0.2), 0.9), offset=(0, 0.22)), 0.6)


def splash() -> Signal:
    """Something hitting water: a hollow plop, then the hiss of falling spray."""
    plop = envelope(tone((380, 140), 0.12, curve=0.6), 0.002, 0.05)
    spray = envelope(highpass(lowpass(noise(0.5, 51), 5_000), 900), 0.02, 0.18)
    return normalise(mix((plop, 0.8), (spray, 0.9), offset=(0, 0.03)), 0.7)


def squelch() -> Signal:
    """Something landing in thick mud: a low wet slap and a sucking pop."""
    slap = envelope(lowpass(noise(0.2, 61), 900), 0.004, 0.06)
    suck = envelope(tone((160, 420), 0.14, curve=1.8), 0.02, 0.05)
    return normalise(mix((slap, 1.0), (suck, 0.6), offset=(0, 0.06)), 0.65)


def creak() -> Signal:
    """A wooden plank giving way: a dry creak and a crack."""
    groan = envelope(resonate(tone((140, 90), 0.25, saw), 600, 200), 0.03, 0.12)
    crack = envelope(highpass(noise(0.05, 71), 1_500), 0.0005, 0.015)
    return normalise(mix((groan, 0.7), (crack, 1.0), offset=(0, 0.2)), 0.6)


def fizzle() -> Signal:
    """A rocket overheating: a sputter, then the hiss of hot metal cooling."""
    sputter = [x if abs(x) > 0.9 else 0.0 for x in noise(0.25, 81)]
    pops = envelope(lowpass(sputter, 2_500), 0.002, 0.12)
    hiss = envelope(highpass(noise(0.7, 82), 2_500), 0.05, 0.4)
    return normalise(mix((pops, 1.0), (hiss, 0.6), offset=(0, 0.12)), 0.6)


def flutter_loop() -> Signal:
    """A wing fluttering: a fast, harsh buzz of the plate shaking in the air."""
    duration = 1.0
    rattle = resonate(noise(duration, 91), 260.0, 140.0)
    out: Signal = []
    for i, x in enumerate(rattle):
        t = i / RATE
        beat = 0.5 + 0.5 * square((t * 17.0) % 1.0)
        out.append(x * beat)
    return normalise(seamless(lowpass(out, 1_800), 0.05), 0.6)


def glug() -> Signal:
    """The driver going under: a few sinking bubbles."""
    parts = [
        (envelope(tone((300 + 90 * i, 520 + 60 * i), 0.09, curve=0.5), 0.004, 0.04), 0.8)
        for i in range(4)
    ]
    return normalise(mix(*parts, offset=(0, 0.16, 0.3, 0.47)), 0.6)


def power_down() -> Signal:
    sweep = tone((420, 60), 0.9, triangle, curve=0.5)
    return normalise(envelope(lowpass(sweep, 1_400), 0.01, 0.4), 0.6)


def stuck() -> Signal:
    a = envelope(tone(392, 0.22, triangle), 0.004, 0.1)
    b = envelope(tone((330, 262), 0.4, triangle), 0.004, 0.18)
    return normalise(mix((a, 1.0), (b, 1.0), offset=(0.0, 0.2)), 0.5)


def chime() -> Signal:
    return normalise(
        mix((_bell([880, 2_210], 1.0, 0.35), 1.0), (_bell([1_320], 1.0, 0.3), 0.7)), 0.5
    )


def refuel() -> Signal:
    """A bright rising blip with a little fizz: energy coming back."""
    a = envelope(tone(587.33, 0.09, triangle), 0.003, 0.05)
    b = envelope(tone((880, 1_175), 0.22, triangle, curve=0.6), 0.003, 0.12)
    fizz = envelope(highpass(noise(0.18, 12), 3_000), 0.01, 0.1)
    return normalise(mix((a, 1.0), (b, 1.0), (fizz, 0.25), offset=(0.0, 0.07, 0.07)), 0.55)


def trick() -> Signal:
    """A quick bright run up with a sparkle on top: a stunt landed."""
    notes = [659.25, 880.0, 1_318.5]
    parts = [
        (envelope(mix((tone(f, 0.16, triangle), 1.0), (tone(f * 2, 0.16), 0.25)), 0.003, 0.1), 1.0)
        for f in notes
    ]
    sparkle = envelope(highpass(noise(0.25, 21), 5_000), 0.01, 0.16)
    return normalise(mix(*parts, (sparkle, 0.18), offset=(0.0, 0.06, 0.12, 0.12)), 0.55)


def fanfare() -> Signal:
    notes = [523.25, 659.25, 783.99, 1_046.5]
    lengths = [0.14, 0.14, 0.14, 0.6]
    parts = [
        (envelope(mix((tone(f, d, triangle), 1.0), (tone(f * 2, d), 0.2)), 0.005, d * 0.6), 1.0)
        for f, d in zip(notes, lengths, strict=True)
    ]
    return normalise(mix(*parts, offset=(0.0, 0.12, 0.24, 0.36)), 0.6)


ONE_SHOTS: dict[str, Callable[[], Signal]] = {
    "click": ui_click,
    "select": ui_select,
    "place": place,
    "remove": remove,
    "error": error,
    "confirm": confirm,
    "start": run_start,
    "clunk": clunk,
    "thud": thud,
    "slam": slam,
    "snap": snap,
    "clank": clank,
    "crash": crash,
    "power_down": power_down,
    "stuck": stuck,
    "chime": chime,
    "fanfare": fanfare,
    "trick": trick,
    "refuel": refuel,
    "thunder": thunder,
    "pop": pop,
    "caw": caw,
    "splash": splash,
    "squelch": squelch,
    "creak": creak,
    "glug": glug,
    "fizzle": fizzle,
}
"""Sounds played once per event."""

LOOPS: dict[str, Callable[[], Signal]] = {
    "thrust": thrust_loop,
    "whir": whir_loop,
    "wind": wind_loop,
    "flutter": flutter_loop,
}
"""Sounds that play continuously while their level is above zero."""
