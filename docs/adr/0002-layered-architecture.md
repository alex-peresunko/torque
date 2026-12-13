# ADR 0002 — Layered architecture: domain → physics → game

**Status:** accepted

**Decision.** There are three packages, with dependencies pointing downward only:
- `domain` (pure),
- `physics` (pymunk, no pygame),
- `game` (pygame).

`net` (the online leaderboard client, stdlib `urllib` only) sits beside `physics`. It imports
only `domain` and `config`, and `game` uses it.

`app.py` is the composition root. Configuration lives in frozen dataclasses (`config.py`) and is
injected. There is no global mutable state.

**Why.** Game rules and physics behaviour can then be unit- and integration-tested headless and
deterministically. Rendering can change without touching the simulation.

**Consequences.** The renderer reads physics state through small read-only views (`Vehicle`
exposes positions and part handles); it never mutates the simulation.
