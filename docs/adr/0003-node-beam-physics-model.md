# ADR 0003 — Node/beam physics model

**Status:** accepted (validated by `spikes/truss_car.py`); nodes and debris refined by ADR 0010

**Decision.**
| Design element | pymunk representation |
|---|---|
| Node | Small dynamic `Body` and `Circle` (r = 0.1 m). Mass = node mass + ballast. |
| Core node | Larger node (r = 0.25 m, heavier). Its shape has a collision type, so contact with the terrain ends the run. |
| Beam | Dynamic `Body` and `Segment`, joined to each end node by a `PivotJoint`. Triangles form rigid trusses. |
| Spring | A `DampedSpring` plus a `SlideJoint` (travel limits) between two node bodies. No beam body. |
| Wheel | A `Body` and `Circle` attached to its node with a `PivotJoint`. |
| Motor wheel | A wheel plus a `SimpleMotor(ref_beam_body, wheel_body)`. A positive rate drives the vehicle toward +x. |

- **Collision filtering:** every vehicle shape shares a `ShapeFilter(group=VEHICLE)`, so the
  vehicle never collides with itself.
- **Breaking:** after every step, each structural joint's `impulse / dt` is compared with the
  part's break force. When it is exceeded, that part's joints are removed (the beam keeps
  flying as debris).
- **Motor reference body:** a node rotates freely, so torque must react against a beam. A motor
  wheel's node therefore needs at least one beam; validation enforces this.

**Spike results** (triangle truss, two motor wheels, 20 s on sine terrain, 30 iterations):
- maximum strain 0.35%;
- peak joint force about 1.7 kN;
- about 5 µs per step;
- travelled 110 m.

**Consequences.** Long chains of pivot joints get softer; `space.iterations = 30` keeps typical
vehicles stiff. Very large designs may need more iterations, which is a config knob.
