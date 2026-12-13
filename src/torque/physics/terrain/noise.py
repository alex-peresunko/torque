"""Deterministic hashing, value noise and seeded RNGs used by the terrain generator."""

from __future__ import annotations

import math
import random

_MASK64 = (1 << 64) - 1


def hash_unit(seed: int, octave: int, i: int) -> float:
    """Deterministic pseudo-random value in [-1, 1] for a lattice point (splitmix64)."""
    z = (seed * 0x9E3779B97F4A7C15 + octave * 0xBF58476D1CE4E5B9 + i * 0x94D049BB133111EB) & _MASK64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK64
    z ^= z >> 31
    return (z / _MASK64) * 2.0 - 1.0


def value_noise(seed: int, octave: int, t: float) -> float:
    """Smooth 1D value noise in [-1, 1]; ``t`` is measured in lattice cells."""
    i = math.floor(t)
    f = t - i
    s = f * f * (3.0 - 2.0 * f)  # smoothstep
    a, b = hash_unit(seed, octave, i), hash_unit(seed, octave, i + 1)
    return a + (b - a) * s


def smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def rng_for(seed: int, stream: int, index: int) -> random.Random:
    """An independent, reproducible RNG for one (seed, purpose, index) triple."""
    mixed = int((hash_unit(seed, stream, index) + 1.0) * 2**52)
    return random.Random(mixed)
