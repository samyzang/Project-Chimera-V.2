#!/usr/bin/env bash
# Run Chimera on this computer with Docker: no GitHub, no cloud.
#
#   ./scripts/start.sh                 start (first run builds the image, a few minutes)
#   ./scripts/start.sh --with-memory   start, plus the optional Hindsight memory server
#   ./scripts/start.sh stop            stop everything (data is kept)
#   ./scripts/start.sh status          show what is running
#   ./scripts/start.sh logs            follow the logs (Ctrl+C to leave)
#   ./scripts/start.sh token           print the dashboard sign-in token
#   ./scripts/start.sh update          rebuild after you change files, then restart
#
# Needs Docker Desktop (macOS/Windows) or Docker Engine with the compose plugin (Linux).
set -euo pipefail

cd "$(dirname "$0")/.."
URL="http://localhost:8000/ui/"

say() { printf '\033[1m%s\033[0m\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || die "Docker is not installed. Get Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this again."
docker info >/dev/null 2>&1 || die "Docker is installed but not running. Start Docker Desktop, wait for it to say it is running, then run this again."
docker compose version >/dev/null 2>&1 || die "The docker compose plugin is missing. Update Docker Desktop, or install docker-compose-plugin on Linux."

random_secret() {
  if command -v openssl >/dev/null 2>&1; then openssl rand -hex 24
  else LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 48; fi
}

# set_env KEY VALUE: replace KEY's line in .env, or append it.
set_env() {
  local key=$1 value=$2 tmp
  tmp=$(mktemp)
  if grep -q "^${key}=" .env; then
    awk -v k="$key" -v v="$value" 'BEGIN{FS=OFS="="} $1==k {print k "=" v; next} {print}' .env >"$tmp"
  else
    cp .env "$tmp"; printf '%s=%s\n' "$key" "$value" >>"$tmp"
  fi
  cat "$tmp" >.env; rm -f "$tmp"
}

get_env() { grep "^$1=" .env 2>/dev/null | head -1 | cut -d= -f2- || true; }

prepare_env() {
  if [ ! -f .env ]; then
    cp .env.example .env
    chmod 600 .env
    set_env POSTGRES_PASSWORD "$(random_secret)"
    say "Created .env (your settings file). Add your Anthropic API key to it: CHIMERA_ANTHROPIC_API_KEY=..."
  fi
  if [ -z "$(get_env CHIMERA_API_TOKEN)" ]; then
    set_env CHIMERA_API_TOKEN "$(random_secret)"
    say "Generated a dashboard sign-in token."
  fi
}

wait_healthy() {
  printf 'Waiting for Chimera to come up'
  for _ in $(seq 1 90); do
    if curl -fsS http://localhost:8000/health >/dev/null 2>&1; then echo; return 0; fi
    printf '.'; sleep 2
  done
  echo
  die "Chimera did not answer within 3 minutes. Run './scripts/start.sh logs' to see why."
}

open_browser() {
  if command -v open >/dev/null 2>&1; then open "$URL"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1 || true
  fi
}

start() {
  prepare_env
  if [ "${1:-}" = "--with-memory" ]; then
    set_env COMPOSE_PROFILES memory
    set_env CHIMERA_HINDSIGHT_ENABLED true
    [ -n "$(get_env HINDSIGHT_API_LLM_API_KEY)" ] || say "Note: Hindsight needs HINDSIGHT_API_LLM_API_KEY in .env to extract memories."
  fi
  say "Starting Chimera (the first run builds the image and takes a few minutes)..."
  docker compose up -d --build
  wait_healthy
  say "Chimera is running."
  echo "  Dashboard: $URL"
  echo "  Sign-in token: $(get_env CHIMERA_API_TOKEN)"
  echo "  Stop it with: ./scripts/start.sh stop"
  open_browser
}

case "${1:-start}" in
  start|up)       start "${2:-}" ;;
  --with-memory)  start --with-memory ;;
  stop|down)      docker compose down; say "Stopped. Your data is kept in Docker volumes." ;;
  status|ps)      docker compose ps ;;
  logs)           docker compose logs -f --tail 100 ;;
  token)          prepare_env; get_env CHIMERA_API_TOKEN ;;
  update)         prepare_env; docker compose up -d --build; wait_healthy; say "Updated: $URL" ;;
  *)              sed -n '2,13p' "$0"; exit 1 ;;
esac
