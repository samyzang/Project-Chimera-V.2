.PHONY: install up down migrate revision serve worker beat test lint typecheck check \
        ui-install ui-build ui-dev ui-check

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

# --- Dashboard (frontend/, Vue 3 + Vite) -------------------------------------
UI_DIR := frontend

ui-install:     ## Install the dashboard's locked dependencies
	cd $(UI_DIR) && npm ci

$(UI_DIR)/node_modules: $(UI_DIR)/package-lock.json
	cd $(UI_DIR) && npm ci
	@touch $@

ui-build: $(UI_DIR)/node_modules  ## Build the dashboard into frontend/dist (served at /ui)
	cd $(UI_DIR) && npm run build

ui-dev: $(UI_DIR)/node_modules    ## Vite dev server on :5173/ui/, proxying the API on :8000
	cd $(UI_DIR) && npm run dev

ui-check: $(UI_DIR)/node_modules  ## vue-tsc type-check and vitest unit tests
	cd $(UI_DIR) && npm run check

check: lint typecheck test ui-check
