# Torque — notes for Claude

- Python 3.14, uv-managed. Run everything via `uv run ...`.
- Checks that must pass before committing: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`.
- Layering is strict (ADR 0002): `domain` imports nothing internal; `physics` imports only `domain` and `config`; only `game/` and `app.py` may import pygame, moderngl, mapbox-earcut or numpy.
- Physics is SI and y-up. Pixels exist only in `game/render/camera.py`.
- Part numbers live in `docs/parts.md` and `src/torque/domain/parts.py`; keep them in sync.
- Changed how runs play out (physics, part numbers, terrain, rules)? Bump `PHYSICS_VERSION` in `src/torque/domain/sharing.py` and update `tests/integration/test_physics_version.py`.
- Git: start every new feature on its own branch off `main`, and commit there after each logical block. Merge into `main` (fast-forward) and push only when the user asks.
- Headless tests: set `SDL_VIDEODRIVER=dummy` if a test touches pygame.
- Painters draw through `Canvas` (ADR 0008), never on a `pygame.Surface` directly. `GLCanvas` is the game's renderer; `SurfaceCanvas` serves tests, CI and `--software`.
- Must work on Windows, macOS and Linux; CI runs the tests on all three.
