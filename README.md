# Torque

Build a vehicle from beams, springs, ropes, pistons, wings, skids, wheels of three sizes,
motors, rocket thrusters and motor hinges, then see how far it gets over
endless, procedurally generated rough terrain. It is a 2D game with realistic rigid-body physics
(pymunk), drawn in a clean flat-vector style with pygame-ce. Its sound effects are synthesised in code
at startup, so the game ships no audio files.

| Build mode | Run mode |
| --- | --- |
| ![Build mode](docs/screenshots/build.png) | ![Run mode](docs/screenshots/run.png) |

The UI font is [Inter](https://github.com/rsms/inter), bundled under the SIL Open Font
License (`src/torque/assets/fonts/OFL.txt`). All other art is drawn procedurally in code.

## Quick start

```bash
make run        # or: uv sync && uv run torque
```

Run `make help` to see every target.

Designs and best scores are saved under `~/.torque/`. Set `TORQUE_HOME` to use a different folder.

## How to play

**Build mode**
| Input | Action |
|---|---|
| `1`–`9` / toolbar | Beam, Spring, Node, Wheel, Motor wheel, Ballast, Core, Move, Delete |
| `L` `P` `W` `K` | Rope, Piston, Wing, Skid |
| `T` `H` | Thruster, Motor hinge |
| Drag (link tools) | Connect two nodes. Dragging to empty space creates a node there |
| Click a wheel again | Cycle its size: S, M, L |
| Thruster | Click a beam near the end it should push toward; click again to flip |
| Hinge | Click a node where two beams meet, nearer the arm that should swing; click again to flip |
| Right-click | Delete the part under the cursor (Ballast tool: remove 10 kg) |
| `G` | Toggle grid snap |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+S` / `Ctrl+O` / `Ctrl+N` | Save / load / new design |
| `[` `]` / `R` | Change / randomise the terrain seed |
| `D` | Today's daily track (the same seed for everyone) |
| `Ctrl+C` / `Ctrl+V` | Copy this vehicle as a share code / paste a vehicle or challenge code |
| `I` / `X` | With a challenge pasted: take their vehicle / drop the challenge |
| `B` | Online leaderboard for this track (Enter races the selected run as a ghost) |
| `V` | Sound on / off (also in run mode) |
| `Enter` / `Space` | Run (only when there are no errors in the side panel) |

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
| `Space` (hold) | Fire every thruster |
| `W` | Extend every piston and swing every hinge, or bring them back |
| `R` | Restart the same run |
| `C` / Share | After a run: copy it as a challenge code |
| `Esc` / `B` | Back to build |
| Mouse wheel | Zoom |

A run ends when:
- the core touches the ground;
- the vehicle makes no progress for 5 s;
- the battery is empty;
- the vehicle loses all drive because overloaded joints snapped or wheels came off.

Joints break when overloaded: hit a wall hard or land badly off a jump and beams snap and
wheels come off. Triangulated frames and spring suspension spread the load.

**The track** is a sequence of zones, each harder than the last, announced by a sign and a
banner:

| Zone | What it tests |
|---|---|
| Meadow | Nothing much. The opening stretch, and a short rest between harder groups |
| Rolling Hills | Big climbs and descents: power, grip and balance |
| Rock Field | Fields of jagged rocks: ground clearance and suspension |
| Canyon | Ditches and sheer-walled gaps: wheelbase (or speed) to cross them |
| Badlands | Step-ups and ledge drops: climbing faces without flipping |
| Jump Park | Kickers with sheer drops: stability in the air and surviving the landing |

The first five hard zones come in the order above. After that they are drawn at random and
keep growing in size and density. The starter buggy usually ends in its first Canyon (about
300 m); a well-built vehicle can go much further before its battery runs out.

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
- **Online leaderboard.** Each track seed has its own board.
  - New personal bests are posted automatically, under your nickname.
  - Press `B` in build mode to see the board for the current track; pick a run to race its
    ghost.
  - The server is a small Cloudflare Worker in [`server/`](server/README.md). Deploy it once,
    then start the game with `TORQUE_LEADERBOARD_URL=https://…`, or set
    `LeaderboardConfig.url` in `config.py`.
  - Without a server, the board stays off.

Replays are exact on the same version of the game. Across operating systems, floating point may
drift slightly, so a result counts as verified within 1% (at least 0.5 m).

## Development

```bash
make check      # lint + strict mypy + tests with coverage (same as CI)
make format     # auto-fix lint issues and format
uv run pre-commit install   # optional: run checks on every commit
```

Design docs: [`docs/architecture.md`](docs/architecture.md), [`docs/adr/`](docs/adr), [`docs/parts.md`](docs/parts.md).
