# Parts catalogue (v0.1)

This table is the source of truth for `src/torque/domain/parts.py`. Values are starting points
for tuning.

| Part | Cost | Mass | Size | Break force | Notes |
|---|---|---|---|---|---|
| Node | 10 | 0.5 kg | r 0.10 m | — | Connection point; can carry ballast |
| Core | 0 | 5 kg | r 0.25 m | — | Exactly one per design. If it touches the ground, the run ends |
| Beam | 5 / m | 2 kg/m | 0.3–4.0 m | 5 kN per pin | Rigid; pinned at both ends |
| Spring | 20 | 1 kg | 0.4–3.0 m | 4.5 kN total load | k = 4000 N/m, c = 180 N·s/m, travel ±35% of rest length |
| Wheel | 30 | 3 kg | r 0.45 m | 15 kN axle | Free spinning; friction 1.0 |
| Motor wheel | 80 | 5 kg | r 0.45 m | 15 kN axle | Up to 450 N·m torque, up to 14 rad/s; needs a beam on its node |
| Ballast | 5 / unit | 10 kg / unit | on a node | — | At most 5 units per node |

**Joint strength.** Every break force lives in one tunable constant,
`JointStrength` in `parts.py`. Its `scale` multiplies all limits at once. A joint breaks when its
force, smoothed over `response_s` (1/60 s) to ignore solver spikes, exceeds the limit. When an
axle breaks, the wheel and its motor come off the vehicle. The defaults let the starter buggy
take bumps and small jumps but snap joints on a hard landing from about 4–5 m.

**Rules**
- Budget: 1000.
- The battery is shared and holds 300 kJ. Motors draw |torque × relative angular speed|.
- Build area: x ∈ [−4, 4] m, y ∈ [0, 4] m.
- Wheels may extend below y = 0 (the ground line is only a reference).
