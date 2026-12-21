# ADR 0005 — JSON persistence with schema versioning

**Status:** accepted

**Decision.**
- Designs and scores are pydantic models serialised to pretty-printed JSON.
- Every file has a top-level `schema_version` (an int). Loaders reject unknown future versions
  and will migrate older ones when there are any.
- Storage root: `$TORQUE_HOME`, or `~/.torque/` if unset. Designs go in `designs/<name>.json`;
  scores in `scores.json`, keyed by `<design-name>@<seed>`.
- A `scores.json` that cannot be read is moved to `scores.json.bad` and the scores start empty:
  the game must always start, and the player's data is never deleted.
- Settings (volume, mute, changed keys) live in `settings.json`. An unreadable one means defaults.

**Why.** The files are human-readable and diffable, can be used as test fixtures, and can evolve
safely.
