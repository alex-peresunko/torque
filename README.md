# Torque

Build a vehicle from beams, springs, ropes, bungee cords, pistons, wings, skids, wheels of three
sizes, motors, rocket thrusters, motor hinges, balloons and gyros, then see how far it gets over
endless, procedurally generated rough terrain. It is a 2D game with realistic rigid-body physics
(pymunk), drawn with pygame-ce and OpenGL. Every zone has its own time of
day and weather, from a golden morning meadow to an ice field under the aurora. Its sound effects are synthesised in code
at startup, so the game ships no audio files.

| Build mode | Run mode |
| --- | --- |
| ![Build mode](docs/screenshots/build.png) | ![Run mode](docs/screenshots/run.png) |
| ![Cavern](docs/screenshots/cavern.png) | ![Canyon](docs/screenshots/canyon.png) |

The UI font is [Inter](https://github.com/rsms/inter), bundled under the SIL Open Font
License (`src/torque/assets/fonts/OFL.txt`). The engine sound is a recording, "Car Engine" by
soumages on Pixabay (Pixabay Content License), trimmed to `src/torque/assets/sounds/engine.wav`.
All other art and sound is made procedurally in code.

## Quick start

```bash
make run        # or: uv sync && uv run torque
```

Run `make help` to see every target.

Torque runs on Windows, macOS and Linux. It draws with the GPU (OpenGL 3.3) at your screen's
full resolution and refresh rate. On machines without it (old drivers, remote desktops, virtual
machines) it falls back to software drawing by itself; `uv run torque --software` forces that.

Designs and best scores are saved under `~/.torque/`. Set `TORQUE_HOME` to use a different folder.

## How to play

New here? Press `F1` for a one-minute tutorial, or load one of the starter vehicles (`Ctrl+O`):

| Starter | What it shows |
|---|---|
| `starter_buggy` | A plain braced frame with two motor wheels |
| `spring_truck` | Wheels on swinging arms, held by springs |
| `mud_crawler` | Big motor wheels and a high belly |
| `rocket_jumper` | Two rockets for the gaps (`Space`), and a gyro to land level |

**Build mode**
| Input | Action |
|---|---|
| `1`–`9` / toolbar | Beam, Spring, Node, Wheel, Motor wheel, Ballast, Core, Move, Delete |
| `L` `E` `P` `W` `K` | Rope, Bungee, Piston, Wing, Skid |
| `T` `H` `B` `O` `A` | Thruster, Motor hinge, Balloon, Gyro, Battery pack |
| Drag (link tools) | Connect two nodes. Dragging to empty space creates a node there |
| Click a wheel again | Cycle its size: S, M, L |
| Thruster | Click a beam near the end it should push toward; click again to flip. Rockets are numbered in the order you place them |
| Hinge | Click a node where two beams meet, nearer the arm that should swing; click again to flip |
| Balloon / Gyro | Click a node to tie a balloon to it / click a beam to mount a gyro on it |
| Right-click | Delete the part under the cursor (Ballast tool: remove 10 kg; Battery tool: remove a pack) |
| `G` | Toggle grid snap |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+S` / `Ctrl+O` / `Ctrl+N` | Save / load / new design |
| `[` `]` / `R` | Change / randomise the terrain seed |
| `D` | Today's daily track (the same seed for everyone) |
| `Ctrl+C` / `Ctrl+V` | Copy this vehicle as a share code / paste a vehicle or challenge code |
| `I` / `X` | With a challenge pasted: take their vehicle / drop the challenge |
| `V` | Sound on / off (also in run mode) |
| `F1` | Start / close the tutorial |
| `F2` | Settings: volume, sound and your own keys (also in run mode) |
| `Enter` / `Space` | Run (only when there are no errors in the side panel) |

`F2` can change every single-key shortcut here and in run mode. `Ctrl` shortcuts, `Enter`, `Esc`,
the arrow keys and `B` in run mode stay as they are. Settings are kept in `~/.torque/settings.json`.

Rules:
- every design needs exactly one **core** (the driver);
- everything must be connected to the core;
- motor wheels need a beam on their node;
- the total cost must stay within budget.

**Run mode**
| Input | Action |
|---|---|
| `M` | Toggle auto throttle and manual throttle |
| `A`/`D` or `←`/`→` | Manual throttle |
| `Space` | Light the next rocket |
| `W` | Extend every piston and swing every hinge, or bring them back |
| `R` | Restart the same run |
| `F` | Fast-forward: 1x, 2x, 4x, 8x (same physics, same results) |
| `C` / Share | After a run: copy it as a challenge code |
| `Esc` / `B` | Back to build |
| Mouse wheel | Zoom |

A run ends when:
- the core touches the ground;
- the vehicle makes no progress for 5 s;
- the battery is empty and the vehicle has stopped short of a fuel box;
- the vehicle loses all drive because overloaded joints snapped or wheels came off.

Joints break when overloaded: hit a wall hard or land badly off a jump and beams snap and
wheels come off. Triangulated frames and spring suspension spread the load.
Beams longer than 2 m also fold when squeezed end to end: a 3 m one takes less than half the push
of a short one, a 4 m one a quarter. They bow before they go, and the build panel shows the limit
of your longest; brace long spans in the middle. What breaks off stays
solid: you can run over your own lost wheel.

Motors pull hardest at low speed and fade toward their top speed. Rolling downhill faster than
that, they brake a little and charge the battery. Tyres grip best while they roll: a wheel
that spins or slides holds up to a fifth less.

**The track** is a sequence of zones, each harder than the last, announced by a sign and a
banner:

| Zone | What it tests |
|---|---|
| Meadow | Nothing much. The opening stretch, and a short rest between harder groups |
| Rolling Hills | Big climbs and descents: power, grip and balance |
| Rock Field | Fields of jagged rocks: ground clearance and suspension |
| Bog | Pits of thick mud that drag on everything in them: big wheels, power and a light frame |
| Canyon | Ditches and sheer-walled gaps: wheelbase (or speed) to cross them |
| River | Basins of deep water: float across, jump it, or drive through before the driver runs out of air |
| Ice Field | Sheets of ice with almost no grip, between gritty strips: carry momentum up the climbs |
| Badlands | Step-ups and ledge drops: climbing faces without flipping |
| Cavern | A rock roof 5–6 m up with stalactites, and a cliff over the mouth: stay low, balloons burst on the rock |
| Gauntlet | Moving obstacles: a seesaw, a collapsing bridge, a wrecking ball and a crusher. Timing, and nerve |
| Jump Park | Kickers with sheer drops: stability in the air and surviving the landing |

The first ten hard zones come in the order Rolling Hills, Rock Field, Bog, Canyon, River,
Ice Field, Cavern, Badlands, Gauntlet, Jump Park. The driver touching a cave roof or cliff crashes just as on the ground,
and the cliff rises far into the sky, so a flying vehicle has to come down and go through.
After that the zones are drawn at random and keep growing in size and density. The starter buggy usually ends in its first Canyon (about
300 m); a well-built vehicle can go much further.

**Water** fills the River's basins (1.6–4.5 m deep, growing with each River). Every part is
pushed up by the water it displaces: beams, wings and the driver's cabin float; nodes, skids,
ballast and wheels sink. Water drags hard on anything moving through it, and a spinning wheel
paddles slowly forward. If the driver stays fully under water for 3 s, the run ends; the HUD
counts down the air left.

**Mud** fills the Bog's pits (0.45–1 m deep) to the brim. It is heavier than water, so it
holds parts up harder, but it drags far more, even on slow parts, and its bottom is
slippery; wheels that sink in lose speed and battery. **Ice** sheets grip about a ninth as
well as the ground (friction 0.1): wheels spin, braking slides, and a climb that starts on
the ice needs a run-up.

**Gauntlet obstacles** move on their own. A **seesaw** tips you down its far side (or
launches you if you hit it fast). A rope **bridge** over a 6 m chasm drops each plank
1.3 s after you touch it (less in later Gauntlets): don't stop. A spiked **wrecking ball**
swings across the track from a gantry, low in the middle and high at the ends. A **crusher**
slams a stone block down from a shaft that rises out of sight, so nothing goes over it;
its lamp flashes just before it drops. The driver touching any of them crashes, and they
burst balloons. Every obstacle keeps the same rhythm on the same seed.

**Wind** blows against you in every zone after the first (caves are sheltered): a breeze in some, a gale in
others (the zone banner says which), gusting and with updrafts and downdrafts. Near the
ground you barely feel it; higher up it grows to full strength at 10 m and keeps growing, to
2.5 times as strong by 55 m. Balloons and wings catch it most, so a floating or flying vehicle
gets pushed back while a heavy ground vehicle keeps rolling. The HUD shows the wind where the
driver is.

**Flying** has limits. The air drags on everything moving through it, so even a rocket has
a top speed. A wing lifts best tilted a little: past 15° it stalls and loses most of its lift.
Each wing has a top speed through the air (headwind counts): longer wings lift more but give
way sooner, about 90 km/h for a 3 m wing and 130 km/h for a 1 m one. Near it the wing
flutters (it shakes and buzzes, and the HUD warns); stay over it for 0.6 s and it snaps. The
build panel shows the top speed of your longest wing. The air also thins with height: wings
and balloons lose lift from 15 m above the ground and have none at 40 m, so everything that flies
has a ceiling.

**Rockets** are one-shot solid boosters. Each press of `Space` lights the next one, in the
numbered order you placed them; it pushes 500 N for 2.5 s and burns out, and stays on as a
charred tube. Press again while one burns to light another alongside it. Their igniter needs
a charged battery, but the burn takes nothing from it, and fuel boxes don't refill them: the rockets you built with are all you get,
so save them for the gap you can't drive over. The HUD shows how many are left.

**Storm clouds** hang 5.5–8 m over some zones (always one in the first Rock Field, never in
rests or caves). Each one flickers for about a second, then throws lightning at the highest
thing under it, down to 2 m below the cloud: a balloon it hits bursts, and the shock burns a
fifth of the battery (two fifths if it hits the frame). Driving on the ground keeps you out
of reach; floating or flying under a storm does not.

**Birds** fly in flocks 3–8 m over many zones (always over the first Rolling Hills, never
in caves), sweeping back and forth. A bird that flies into a balloon bursts it. They ignore
everything else, but a low flock can reach the balloons of a car that only uses them to
lighten itself.

**Fuel boxes** (green battery crates) sit just past every zone sign. Drive any part of the
vehicle through one to refill the battery to full; the HUD shows how far the next one is.
The battery runs down fast: every metre gained costs charge whatever moves you, and each
running motor draws more on top, even when its wheel spins without grip in mud, on ice or in
the air. Big wheels carry thirstier motors: fast, but they eat the range.
A full battery never lasts past the second box ahead, so you can skip one box at most, and
only a lean vehicle on an easy stretch manages even that. **Battery packs** stretch the range
(+150 kJ each) but weigh 20 kg apiece, so the motors work harder; the build panel
shows the total charge and the most it can last.

## Playing with friends

- **Share a vehicle.** Press `Ctrl+C` in build mode, then send the `TQV1:…` code in any chat.
  Your friend presses `Ctrl+V` to load and save it.
- **Challenge a friend.** After a run, press **Share** (or `C`). The first time, the game asks
  for a nickname. It copies a `TQC1:…` code holding your vehicle, the track seed and every input
  you gave. When your friend pastes it, the game:
  - switches to your track;
  - replays your run to check the distance (marked *verified*);
  - shows your vehicle as a ghost during their run, with a live gap.
- **Daily track.** Press `D` so everyone races the same course today.

Replays are exact on the same version of the game. Across operating systems, floating point may
drift slightly, so a result counts as verified within 1% (at least 0.5 m).

## Development

```bash
make check      # lint + strict mypy + tests with coverage (same as CI)
make format     # auto-fix lint issues and format
uv run pre-commit install   # optional: run checks on every commit
```

Design docs: [`docs/architecture.md`](docs/architecture.md), [`docs/adr/`](docs/adr), [`docs/parts.md`](docs/parts.md).
