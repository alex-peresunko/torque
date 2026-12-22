# ADR 0011 — Long beams buckle

**Status:** accepted. Physics version 3.

**Context.** A beam broke at 5 kN however long it was and whether it was pushed or pulled. Real
struts fold under a push that falls with the square of their length (Euler).

**Decision.**
- A beam longer than 2 m folds when the smoothed push along it passes 5 kN × (2 m / length)²:
  2.2 kN at 3 m, 1.25 kN at 4 m. Pulled, it still takes 5 kN. `JointStrength.buckle_from_m`
  tunes it, and `scale` applies to it too.
- Shorter beams, wings and skids are unchanged.
- A squeezed beam bows (drawing only; its body stays straight), a folded one is drawn with a
  kink, and the build panel shows the longest beam's limit.
- **Reading the direction of the force.** pymunk gives a joint's force only as a magnitude. The
  vector is read from the solver's own struct (`physics/joint_force.py`). That is private to
  pymunk, so its version is capped below 7.5 and a test compares the reading with the public
  magnitude on every platform CI runs.

**Consequences.** Spans over 2 m that carry weight want a brace in the middle. The starter
vehicles drive exactly as before: none of their beams folded in 48 runs, though the 3 m ones
come close (about 2.0 of 2.2 kN).

**Rejected.** Working out the sign from the forces on each node: it is ambiguous wherever beams
line up. Stiff springs instead of pins: they would soften every frame.
