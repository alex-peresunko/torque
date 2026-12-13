# ADR 0006 — Zoned terrain with discrete features

**Status:** accepted (replaces the single noise ramp described in the v0.1 plan)

**Context.** The first terrain was layered value noise whose amplitude ramped up with distance.
Benchmarks showed that it never stopped a vehicle: every run ended with an empty battery, and
lighter designs always won. Noise alone cannot pose specific challenges such as a gap or a
ledge.

**Decision.**
- **Zones.** The track is a sequence of zones: Meadow, Rolling Hills, Rock Field, Canyon,
  Badlands and Jump Park.
  - The first cycle introduces each hard zone once, from easiest to hardest.
  - After that, zones are drawn at random, never the same kind twice in a row, with a short
    Meadow rest after every few.
  - Each hard zone has a level. A **severity** grows with the level, and it sets the size and
    density of features and the height of the hills.
- **Height function.** `height(x) = hills(x) + feature(x)`.
  - The hills are value noise whose layer amplitudes come from the zone style. They blend
    across zone boundaries and fade in after the start pad.
  - Features are piecewise-linear offsets that start and end at zero: mesas, sunken steps,
    ditches, gaps, kickers and rock fields. They are placed inside a zone, away from its
    edges, and never overlap.
- **Purity.** Everything derives from `(seed, config, x)`. Seeded RNGs are made per zone and
  per purpose, and zones are planned lazily but append-only, so the same seed always gives the
  same track.
- **Sharp walls.** Chunks sample every feature corner as well as the uniform grid, so walls
  and lips stay exact in the physics.
- **Fair faces.** Faces a vehicle must climb start gentle (about 35°) and steepen with severity.
  Drops can be sheer. Early sheer up-walls were tried, and they acted as a fixed crash point
  for every design in auto mode.

**Tuning (headless benchmark, 8 seeds).**
- The starter buggy ends around 300 m, in its first Canyon.
- Low, ballasted designs get stuck in the Rock Field (about 200 m).
- A sprung four-wheeler reaches 600–950 m. The battery (300 kJ) limits only those long runs.

**Consequences.** The renderer can colour the ground per zone, signpost zone entrances and
draw rocks and exposed strata, because the generator exposes `zone_at`, `hill_height` and
`feature_at`. Tuning knobs live in `TerrainConfig` (zone lengths, blend, margins, severity
growth) and in the zone styles and feature builders in `physics/terrain/`.
