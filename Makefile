.PHONY: help install run lint format typecheck test check clean

help:  ## Show available targets
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-10s %s\n", $$1, $$2}'

install:  ## Install dependencies into .venv
	uv sync

run: install  ## Start the game
	uv run torque

lint:  ## Lint and check formatting
	uv run ruff check .
	uv run ruff format --check .

format:  ## Auto-fix lint issues and format code
	uv run ruff check --fix .
	uv run ruff format .

typecheck:  ## Run mypy (strict)
	uv run mypy

test:  ## Run tests with coverage
	uv run pytest --cov=torque

check: lint typecheck test  ## Run all checks (same as CI)

clean:  ## Remove caches and build artefacts
	rm -rf .mypy_cache .ruff_cache .pytest_cache .coverage htmlcov dist build
