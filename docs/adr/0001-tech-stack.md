# ADR 0001 — Tech stack: Python 3.14, pygame-ce, pymunk

**Status:** accepted

**Context.** The game needs realistic 2D rigid-body physics (joints, motors, friction, springs),
simple primitive rendering, and fast iteration in Python.

**Decision.**
- **pymunk 7** (Chipmunk2D) for physics. It is mature, fast (about 5 µs per step for a small
  vehicle, measured in `spikes/truss_car.py`), ships typed, and has every joint we need.
- **pygame-ce** for the window, input and primitive drawing.
- **pydantic v2** for the serialisable domain models.
- **Python 3.14**, the newest version with wheels for all three.

**Consequences.** Rendering is CPU-side and immediate-mode, which is enough for primitive
graphics. Moving to a GPU renderer later would only touch `game/`.
