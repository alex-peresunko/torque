# ADR 0007: Sharing by code, and verification by replay

**Status:** accepted

**Context.** Players want to swap vehicles and compete on results with friends, with no account
or server needed to start.

**Decision.**
- A run is fully decided by the design, the terrain seed and the player's inputs, because physics
  runs at a fixed step (ADR 0004).
  - `RunSession` logs each input that changes something as `InputEvent(step, kind, value)`
    (`domain/inputs.py`).
  - `physics/replay.py` re-drives a fresh session from that log.
- Share codes (`domain/sharing.py`) are a kind/version prefix followed by base64url of
  zlib-compressed JSON:
  - `TQV1:` holds a `VehicleDesign`;
  - `TQC1:` holds a `Challenge`: design, seed, nickname, distance, time, inputs and game version.
- Decoding is defensive. It caps the inflated size at 256 KiB, tolerates whitespace from chat
  line-wrapping, and reports errors in plain words.
- A pasted challenge is replayed to verify it. The tolerance is 1% or 0.5 m, whichever is
  larger, because floating point can differ across platforms.
- The same replay drives the ghost vehicle. It runs in its own physics space, in lockstep with
  the player's run.
- The daily seed is a SHA-256 of the UTC date. Its value for a given day must never change.
- The player profile (`profile.json`: nickname and a random secret token) lives beside the
  scores.

**Consequences.**
- Codes for a typical run are a few KB.
- A cheater would have to produce an input log that actually reaches the claimed distance. That
  is "playing well" or a tool-assisted run, and we accept it.
- Any change to physics behaviour invalidates old replays. Challenges carry `game_version`, so
  verification can say why it failed.
- The online leaderboard (`server/`, a Cloudflare Worker with D1) stores the same `TQC1`
  payloads.
  - Each player's best per seed is kept under a nickname bound to a hashed secret token.
  - The server checks only format and plausibility. Clients verify a run by replay when they
    pick it.
  - The game talks to the server through `net/leaderboard.py` on a background thread. Scenes
    poll for replies, so the frame loop never blocks on the network.
