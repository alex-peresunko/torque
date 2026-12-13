# ADR 0004 — Fixed 120 Hz physics step with accumulator

**Status:** accepted

**Decision.**
- Physics always steps with `dt = 1/120 s`.
- Real frame time goes into an accumulator. Whole steps are consumed from it, with at most
  `max_substeps` per frame.
- Rendering happens once per frame.

**Why.** Joint stability and break thresholds depend on dt. A fixed dt makes runs deterministic:
the same design and seed with the same inputs give the same result, which tests rely on.
