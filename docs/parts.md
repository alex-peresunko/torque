# Parts catalogue (v0.1)

This table is the source of truth for `src/torque/domain/parts.py`. Values are starting points
for tuning.

| Part | Cost | Mass | Size | Break force | Notes |
|---|---|---|---|---|---|
| Node | 10 | 0.5 kg | r 0.10 m | — | Connection point; can carry ballast |
| Core | 0 | 5 kg | r 0.25 m | — | Exactly one per design. If it touches the ground, the run ends |
| Beam | 5 / m | 2 kg/m | 0.3–4.0 m | 9 kN | Rigid; pinned at both ends |
| Spring | 20 | 1 kg | 0.4–3.0 m | 7 kN | k = 4000 N/m, c = 180 N·s/m, travel ±35% of rest length |
| Wheel | 30 | 3 kg | r 0.45 m | — | Free spinning; friction 1.0 |
| Motor wheel | 80 | 5 kg | r 0.45 m | — | Up to 450 N·m torque, up to 14 rad/s; needs a beam on its node |
| Ballast | 5 / unit | 10 kg / unit | on a node | — | At most 5 units per node |

**Rules**
- Budget: 1000.
- The battery is shared and holds 200 kJ. Motors draw |torque × relative angular speed|.
- Build area: x ∈ [−4, 4] m, y ∈ [0, 4] m.
- Wheels may extend below y = 0 (the ground line is only a reference).
