# syntax=docker/dockerfile:1.7

# --- Dashboard: build frontend/dist in a Node stage ---------------------------
FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig*.json ./
COPY frontend/src ./src
COPY frontend/tests ./tests
RUN npm run build

# --- API ------------------------------------------------------------------------
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:/usr/local/bin:$PATH"

RUN pip install --no-cache-dir "uv==0.11.*"

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY prompts ./prompts
COPY migrations ./migrations
COPY alembic.ini ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
# The dashboard, served by the API at /ui.
COPY --from=ui /ui/dist ./frontend/dist
ENV CHIMERA_UI_DIST_DIR=/app/frontend/dist

RUN useradd --create-home --uid 10001 chimera \
    && mkdir -p /app/workspaces /app/state && chown chimera /app/workspaces /app/state
ENV CHIMERA_BEAT_SCHEDULE_PATH=/app/state/celerybeat-schedule
USER chimera
EXPOSE 8000
CMD ["chimera", "serve"]
