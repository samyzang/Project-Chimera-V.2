.PHONY: install up down migrate revision serve worker beat test lint typecheck check

install:        ## Install dependencies (incl. dev tools)
	uv sync

up:             ## Start the full stack in Docker
	docker compose up -d --build

down:
	docker compose down

migrate:        ## Apply migrations to CHIMERA_DATABASE_URL
	uv run chimera migrate

revision:       ## Autogenerate a migration: make revision m="message"
	uv run alembic revision --autogenerate -m "$(m)"

serve:
	uv run chimera serve --reload

worker:
	uv run chimera worker

beat:
	uv run chimera beat

test:
	uv run pytest

lint:
	uv run ruff check . && uv run ruff format --check .

typecheck:
	uv run mypy src

check: lint typecheck test
