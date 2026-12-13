# Torque

Build a vehicle from nodes, beams, springs, wheels and motors, then see how far it gets over
endless, procedurally generated rough terrain. It is a 2D game with realistic rigid-body physics
(pymunk) and primitive graphics (pygame-ce).

## Quick start

```bash
uv sync
uv run torque
```

## Development

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov=torque
uv run pre-commit install   # optional: run checks on every commit
```

Design docs: [`docs/architecture.md`](docs/architecture.md), [`docs/adr/`](docs/adr), [`docs/parts.md`](docs/parts.md).
