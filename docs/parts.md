# Parts catalogue

This table is the source of truth for `src/torque/domain/parts.py`. Values are starting points
for tuning.

| Part | Cost | Mass | Size | Break force | Notes |
|---|---|---|---|---|---|
| Node | 10 | 0.5 kg | r 0.10 m | — | Connection point; can carry ballast |
| Core | 0 | 5 kg | r 0.25 m | — | Exactly one per design. If it touches the ground, the run ends |
| Beam | 5 / m | 2 kg/m | 0.3–4.0 m | 5 kN per pin; over 2 m it folds under a push of 5 kN × (2 m / length)² | Rigid; pinned at both ends |
| Spring | 20 | 1 kg | 0.4–3.0 m | 4.5 kN total load | k = 4000 N/m, c = 180 N·s/m, travel ±35% of rest length |
| Rope | 2 / m | 0.3 kg/m | 0.3–5.0 m | 4 kN tension | Holds its ends at most its build length apart; goes slack when pushed |
| Bungee | 4 / m | 0.4 kg/m | 0.3–4.0 m | 4.5 kN total pull | Slack when pushed; when stretched pulls k·Δl with k = 2500 N / length (softer when longer), up to double its length; damped only while taut |
| Piston | 60 | 4 kg | 0.5–3.0 m | — (yields at 6 kN) | Rigid strut; `W` extends it to 150% of its build length at 1.2 m/s, and back |
| Wing | 15 / m | 1 kg/m | 0.5–3.0 m | 5 kN per pin; snaps after 0.6 s over its top speed | Rigid plate with air force −k·L·(v·n)·\|v\|·n, k = 8 N·s²/m³, plus skin drag 0.005·k·L·\|v\|²; stalls past 15°; top speed 43 − 6·L m/s (see Air) |
| Skid | 12 / m | 3 kg/m | 0.3–3.0 m | 9 kN per pin | Thick rigid plate, friction 0.15: slides over rocks and ledges |
| Wheel | 30 | 3 kg | r 0.45 m | 15 kN axle | Free spinning; friction 1.0. Prices are for size M (see below) |
| Motor wheel | 80 | 5 kg | r 0.45 m | 15 kN axle | Up to 450 N·m torque, up to 14 rad/s (see Motors); draws charge while spinning under throttle, even without grip (more for bigger wheels); needs a beam, wing or skid on its node |
| Thruster | 60 | 3 kg | on a rigid link | — | One-shot solid rocket: `Space` lights the next one in placing order; it pushes 500 N along its link for 2.5 s, then is spent. No battery |
| Motor hinge | 70 | 2 kg | on a node | — | Joins two rigid links; `W` swings the arm 90° (up to 1200 N·m, 3 rad/s) and back; holds its angle otherwise |
| Balloon | 40 | 0.3 kg | on a node | — | Pulls the node up with 130 N (about 13 kg) and drags in the air with −0.6·\|v\|·v; the pull fades in thin air like a wing's lift; one per node |
| Gyro | 90 | 4 kg | on a rigid link | — | Turns its link back to its build angle at up to 3 rad/s with up to 300 N·m; draws \|torque × spin\|; limp with an empty battery |
| Ballast | 5 / unit | 10 kg / unit | on a node | — | At most 5 units per node |
| Battery pack | 40 / pack | 20 kg / pack | on a node (not the core, not with ballast) | — | +150 kJ each; at most 2 per node, a block of about 37 × 44 cm (49 × 60 cm with two). Fuel boxes refill packs too |

**Wheel sizes.** Click a wheel again with its tool to cycle S → M → L. Motor torque and top
spin rate are the same for every size, so big wheels are faster and climb steps more easily
but push less hard; small ones are cheap, light and strong.

| Size | Radius | Cost × | Mass × |
|---|---|---|---|
| S | 0.30 m | 0.6 | 0.55 |
| M | 0.45 m | 1.0 | 1.0 |
| L | 0.70 m | 1.6 | 1.9 |

Springs, ropes, bungees and pistons have no body of their own: their mass, and a hinge's or
balloon's, is added to the nodes they join. A thruster's or gyro's mass is added to its link.
When a link breaks, its thruster stops (an unlit one is skipped) and any hinge or gyro on it
is lost.

**Tyres.** Every wheel rides on a tyre: a damped spring between the wheel and its node, sized
per vehicle so each wheel sags 8% of its radius under an even share of the weight (damping
ratio 0.3). Past 18% of the radius the tyre bottoms out on the rim, a hard stop. Landings
squash the tyres and settle instead of popping back up. A tyre holds best while it rolls: as its
tread starts to slide (0.5 m/s) it loses grip, down to 80% at 3 m/s. Rolling resistance is 4% of
the load each wheel carries, so a wheel in the air spins freely. Values live in `TyreSpec`.

**Motors.** A motor has its full torque up to 60% of its top spin rate; from there it fades to
none at the top. A wheel turning faster than its motor is told to (downhill) is braked with up to
30% of full torque, and half of that work goes back into the battery. Values live in
`MotorWheelSpec`.

**Joint strength.** Every break force lives in one tunable constant,
`JointStrength` in `parts.py`. Its `scale` multiplies all limits at once. A joint breaks when its
force, smoothed over `response_s` (1/60 s) to ignore solver spikes, exceeds the limit. When an
axle breaks, the wheel and its motor come off the vehicle. Pieces that came off are solid to the
vehicle once they are clear of it. The defaults let the starter buggy
take bumps and jumps but snap joints on a hard landing from about 7 m.

**Nodes** turn with the frame: a frame lying on the ground scrapes along on its nodes instead of
rolling on them. A node held only by ropes, springs, bungees or pistons spins freely.

**Water.** In a River's water every part is pushed up by the weight of the water it
displaces (all of it when fully under, a share when partly), at the middle of its wet piece.
Values live in `WaterSpec`.

| Part | Displaces | Floats? |
|---|---|---|
| Core | 9 kg | yes (5 kg) |
| Node | 0.2 kg | no |
| Beam | 4 kg/m | yes (2 kg/m) |
| Wing | 3 kg/m | yes (1 kg/m) |
| Skid | 1 kg/m | no |
| Wheel | half its mass | no |

Ballast, battery packs, and the mass springs, ropes, hinges, balloons, thrusters and gyros
add to their node or link, displace nothing. Under water each part drags with −60·size·|v|·v N (size is a
round part's diameter or a link's length); a wheel's drag acts 0.6 × its radius below its
centre, so spinning it paddles. The driver lasts 3 s with the core fully under water.

**Mud** (Bog pits) works the same way, but it is 1.6× as heavy as water, drags with
−(400·|v| + 900)·size·v N, and grips a spinning wheel half as well (its drag acts 0.3 × the
radius below the centre). The driver lasts 3 s with the core fully in mud too. The ground
grips with friction 0.9, ice sheets 0.1 and the bottom of a mud pit 0.4 (`TerrainConfig`).

**Rules**
- Budget: 1000.
- Air: every part feels its speed through the air (velocity minus wind). Balloons and wings
  have air forces of their own. The bare parts of each connected piece feel 0.12·S·|U|·U N,
  where U is the air's velocity past the piece's centre of mass and S the sum of its parts'
  sizes: a node's or wheel's diameter, or 0.15 × a link's length. It is shared out by mass, so
  it doesn't slow a spin. The wind is 0.3× at the ground, full at 10 m and grows evenly to
  2.5× at 55 m. A wing's flat-plate force is split into drag and lift. Past 15° angle
  of attack the lift falls to 35% over the next 10°. Skin drag 0.005·k·L·|v|² always acts
  against the airflow, capping lift-to-drag near 7. A wing's whole air force fades from 15 m
  to 40 m above the ground (thin air), and so does a balloon's lift.
  A wing of span L flutters above 43 − 6·L m/s through
  the air (it shows stress from 85% of that) and snaps after 0.6 s over it; time under the
  limit heals the flutter at the same rate.
- The battery is shared and holds 300 kJ, plus 150 kJ per battery pack. Every metre of new
  forward progress costs 300 kJ / 300 m = 1 kJ. A motor wheel under throttle also draws
  0.3 × size scale × max torque × |throttle × spin|, grip or no grip, where the size scale
  is the wheel's mass scale (0.55 small, 1 medium, 1.9 large): rolling, that is about
  0.17 / 0.3 / 0.37 kJ per metre per motor. Motors, hinges and gyros also draw |torque ×
  relative angular speed|, pistons |force × extension speed|. With motors running, a full
  built-in battery falls short of 200 m, the least three gaps between fuel boxes span, so
  at most one box can be skipped. Rockets carry their own fuel but need charge to light. With an empty battery,
  pistons and hinges lock where they are.
- Build area: x ∈ [−4, 4] m, y ∈ [0, 4] m.
- Wheels may extend below y = 0 (the ground line is only a reference).
