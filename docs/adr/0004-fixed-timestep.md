# ADR 0004 — Fixed 120 Hz physics step with accumulator

**Status:** accepted

**Decision.**
- Physics always steps with `dt = 1/120 s`.
- Real frame time goes into an accumulator. Whole steps are consumed from it, with at most
  `max_substeps` per frame.
- Rendering happens once per frame.

**Why.** Joint stability and break thresholds depend on dt. A fixed dt makes runs deterministic:
the same design and seed with the same inputs give the same result, which tests rely on.

**Rendering between steps.** A frame consumes one, two or three steps depending on timing,
so drawing the raw state makes the vehicle stutter against the smoothly scrolling world.
The Run scene snapshots every body's pose before the last step of a frame and draws the
vehicle `alpha = accumulator / dt` of the way from that pose to the current one
(`physics/interpolation.py`). The exact poses are restored right after drawing, so the
simulation and replays are unaffected.
