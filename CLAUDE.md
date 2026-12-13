# Torque — notes for Claude

- Python 3.14, uv-managed. Run everything via `uv run ...`.
- Checks that must pass before committing: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`.
- Layering is strict (ADR 0002): `domain` imports nothing internal; `physics` and `net` import only `domain` and `config`; only `game/` and `app.py` may import pygame.
- `server/` is the leaderboard Worker (TypeScript): `cd server && npm test && npm run typecheck`.
- Physics is SI and y-up. Pixels exist only in `game/render/camera.py`.
- Part numbers live in `docs/parts.md` and `src/torque/domain/parts.py`; keep them in sync.
- Git: commit directly to `main` after each logical block; no branches.
- Headless tests: set `SDL_VIDEODRIVER=dummy` if a test touches pygame.
