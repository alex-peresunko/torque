# Torque — Architecture

## Goal
A 2D vehicle-building game. In **Build mode** the player places nodes and connects them with beams,
springs and wheels (some motorised). In **Run mode** the design is turned into a rigid-body
simulation that drives over an endless, seeded track of increasingly hard zones (see ADR 0006)
until it fails. Score =
distance travelled.

## Layers

```
┌──────────────────────────────────────────────┐
│ game/      pygame: scenes, rendering, UI,    │  imports physics + domain
│            input, camera                     │
├──────────────────────────────────────────────┤
│ physics/   pymunk: world, terrain, vehicle   │  imports domain only
│            factory, runtime vehicle, session │
├──────────────────────────────────────────────┤
│ domain/    pure Python + pydantic: parts     │  imports nothing project-internal
│            catalogue, design model,          │
│            validation, persistence           │
└──────────────────────────────────────────────┘
config.py  frozen dataclasses shared by all layers (no behaviour)
app.py     composition root: wires config, repositories and scenes; owns the main loop
```

Dependencies point strictly downward (see ADR 0002). `domain` and `physics` never import pygame,
so all game rules and physics are testable headless.

## Data flow

```
VehicleDesign (domain, serialisable)
     │ validate(design, rules) -> list[Issue]           (domain/validation.py)
     ▼
VehicleFactory.build(design, world, spawn)              (physics/factory.py)
     ▼
Vehicle (physics runtime: bodies, joints, motors, battery)
     ▼
RunSession(world, vehicle, terrain, rules)              (physics/session.py)
     │ update(dt): throttle, energy, breaks, end conditions, distance
     ▼
RunResult(distance, reason, time)  ──► ScoreRepository (best per design+seed)
```

## Units and coordinates
- Physics uses SI units: metres, kilograms, seconds, newtons, joules.
- World space is **y-up**. Pixels and y-down exist only inside `game/render/camera.py`.
- Design space: the same metres. The origin sits on the build-area ground line. A design is placed
  in the world by translating it so that its lowest point is a small clearance above the terrain
  start pad.

## Main loop (ADR 0004)
- Physics runs at a fixed `dt = 1/120 s`, using an accumulator.
- Rendering runs once per frame, capped at 60 fps.
- No more than `max_substeps` physics steps run per frame, to avoid a spiral of death.
- Scenes implement `handle_event`, `update(dt)` and `draw(surface)`. The `SceneManager` swaps
  between them.

## Physics model
The model is described in ADR 0003. In short:
- nodes are small bodies;
- beams are bodies pinned to nodes;
- springs are damped springs with travel limits;
- wheels pivot on nodes;
- motors torque a wheel against a beam;
- joints break when force exceeds the part's limit.

## Persistence (ADR 0005)
- Designs and scores are stored as JSON files with a `schema_version` field.
- They live in the user data directory (`~/.torque/` by default), which can be overridden with
  `TORQUE_HOME`.
- Starter designs ship in `assets/designs/`.
