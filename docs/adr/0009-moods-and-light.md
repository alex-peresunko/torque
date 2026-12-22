# ADR 0009 — Every zone has its own light

**Status:** accepted

**Context.** All eleven zones shared one noon sky, so they differed only in ground colour. The
sky and clouds were painted sprites, and everything was lit the same everywhere.

**Decision.**
- A **`Mood`** (`game/render/moods.py`) describes the light of a zone kind: sky colours, sun or
  moon, fog, daylight tint, clouds, stars, aurora and what drifts in the air. `mood_at` fades
  one into the next over 36 m. Painters take their light from it and never hard-code a time
  of day. The sun always stands on the right, because painted highlights assume it.
- The **sky is a shader** (`gl/sky.py`): clouds and aurora at half resolution, then gradient,
  sun, stars and clouds at full resolution, with a little noise against banding.
- **`Canvas.set_light(color, lamps)`** lights everything drawn after it: a daylight tint plus up
  to 12 lamps (headlight, flames, lightning, crystals, fuel boxes). Things that shine
  by themselves are drawn inside `canvas.unlit()`, and the HUD after `set_light()`.
- **`Canvas.mirror`** reflects what is already drawn, for water, ice and the workshop deck, so
  it is called after the vehicle.
- **`Canvas.mesh`** takes many triangles at once as arrays; the grass uses it. Painters check
  `canvas.rich` before preparing detail only the GPU draws.
- **Build mode** (`render/workshop.py`) uses the same landscape in its own mood.
- All of it is paint: decorations read the simulation and never change it, so replays and
  `PHYSICS_VERSION` are unaffected.

**Consequences.**
- `SurfaceCanvas` keeps the moods (sky gradient, tint, fog) but has no lamps, reflections,
  grass blades or shader clouds.
- Every change of light flushes the batch, so self-lit things should be grouped.
- A new zone kind needs a `Mood` as well as a `Scenery` and a ground palette; a test checks it.
