#!/usr/bin/env bash
# bootstrap_local.sh — LOCAL DEV ONLY: wait for Postgres + migrations, seed app_user.
#
# Idempotent: safe to run multiple times (upserts the login row).
#
# Usage (from repo root, after `docker compose up -d` or `bash scripts/up.sh`):
#   export AMS_LOCAL_DEV_PASSWORD='choose-a-local-password'
#   bash scripts/bootstrap_local.sh
#
# Optional:
#   AMS_LOCAL_DEV_EMAIL=admin@example.com   (default)
#   COMPOSE_ENV_FILE=.env                   (default)
#
# PowerShell equivalent: scripts/bootstrap_local.ps1

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ENV_FILE="${COMPOSE_ENV_FILE:-.env}"
SEED_SQL="$ROOT/scripts/seed_local_auth_user.sql"
EMAIL="${AMS_LOCAL_DEV_EMAIL:-admin@example.com}"

log()  { printf '\033[1;34m[bootstrap]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[bootstrap]\033[0m %s\n' "$*" >&2; }
err()  { printf '\033[1;31m[bootstrap]\033[0m %s\n' "$*" >&2; }

if [[ ! -f "$ENV_FILE" ]]; then
  err "missing $ENV_FILE — copy env.docker.example to .env and set POSTGRES_PASSWORD"
  exit 2
fi

if [[ -z "${AMS_LOCAL_DEV_PASSWORD:-}" ]]; then
  err "AMS_LOCAL_DEV_PASSWORD is not set."
  err "Example: export AMS_LOCAL_DEV_PASSWORD='your-local-only-password'"
  err "Then re-run: bash scripts/bootstrap_local.sh"
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  err "docker not found in PATH"; exit 2
fi
if ! docker info >/dev/null 2>&1; then
  err "docker daemon not reachable"; exit 2
fi

if ! grep -qE '^POSTGRES_PASSWORD=.+' "$ENV_FILE"; then
  err "POSTGRES_PASSWORD must be set in $ENV_FILE"
  exit 2
fi

pg_ready() {
  docker compose exec -T postgres sh -c 'pg_isready -U "${POSTGRES_USER:-aep}" -d "${POSTGRES_DB:-aep}"' >/dev/null 2>&1
}

log "waiting for PostgreSQL (service: postgres)"
deadline=$(( $(date +%s) + 120 ))
until pg_ready; do
  if (( $(date +%s) > deadline )); then
    err "timeout waiting for postgres"; exit 1
  fi
  sleep 2
done

log "waiting for control-plane migrations (alembic_version)"
deadline=$(( $(date +%s) + 300 ))
until docker compose exec -T postgres sh -c 'psql -U "${POSTGRES_USER:-aep}" -d "${POSTGRES_DB:-aep}" -tAc "SELECT 1 FROM information_schema.tables WHERE table_schema='\''public'\'' AND table_name='\''alembic_version'\'' LIMIT 1"' \
  | grep -q 1; do
  if (( $(date +%s) > deadline )); then
    err "timeout waiting for alembic_version — is control-plane healthy?"
    docker compose ps control-plane || true
    exit 1
  fi
  sleep 3
done

log "seeding local dashboard login for $EMAIL (table: app_user)"
PG_USER="$(docker compose exec -T postgres printenv POSTGRES_USER | tr -d '\r')"
PG_DB="$(docker compose exec -T postgres printenv POSTGRES_DB | tr -d '\r')"
docker compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" \
  -v email="$EMAIL" -v password="$AMS_LOCAL_DEV_PASSWORD" \
  -f - < "$SEED_SQL"

log "optional smoke checks"
if curl -sf --max-time 5 http://127.0.0.1:8003/health >/dev/null; then
  log "control-plane /health OK"
else
  warn "control-plane /health not reachable yet (stack may still be starting)"
fi

if curl -sf --max-time 5 -o /dev/null -w '' http://127.0.0.1:3000/login; then
  log "dashboard /login OK — open http://127.0.0.1:3000/login"
else
  warn "dashboard /login not reachable on host port 3000"
fi

log "done. Sign in with email=$EMAIL and the password you set in AMS_LOCAL_DEV_PASSWORD"
