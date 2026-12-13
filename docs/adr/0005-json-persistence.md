# ADR 0005 — JSON persistence with schema versioning

**Status:** accepted

**Decision.**
- Designs and scores are pydantic models serialised to pretty-printed JSON.
- Every file has a top-level `schema_version` (an int). Loaders reject unknown future versions
  and will migrate older ones when there are any.
- Storage root: `$TORQUE_HOME`, or `~/.torque/` if unset. Designs go in `designs/<name>.json`;
  scores in `scores.json`, keyed by `<design-name>@<seed>`.

**Why.** The files are human-readable and diffable, can be used as test fixtures, and can evolve
safely.
