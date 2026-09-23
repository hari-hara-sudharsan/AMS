#!/usr/bin/env bash
# smoke_local_stack.sh — LOCAL DEV: quick HTTP checks after compose + bootstrap.
# Exits non-zero on the first required check failure. Does not print secrets.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

EMAIL="${AMS_LOCAL_DEV_EMAIL:-admin@example.com}"
PASSWORD="${AMS_LOCAL_DEV_PASSWORD:-}"

fail() { echo "[smoke] FAIL: $*" >&2; exit 1; }
ok()   { echo "[smoke] OK: $*"; }

curl_ok() {
  local url="$1"
  curl -sf --max-time 10 "$url" >/dev/null || fail "$url"
  ok "$url"
}

curl_ok "http://127.0.0.1:8003/health"
curl_ok "http://127.0.0.1:8001/health"
curl_ok "http://127.0.0.1:8181/health"
if curl -sf --max-time 10 "http://127.0.0.1:8004/health" >/dev/null; then
  ok "http://127.0.0.1:8004/health"
else
  echo "[smoke] WARN: compressor health failed (may be degraded without model weights)"
fi

curl -sf --max-time 10 "http://127.0.0.1:8002/scheduler/status" >/dev/null \
  && ok "http://127.0.0.1:8002/scheduler/status" \
  || fail "action-item-engine scheduler/status"

docker compose exec -T valkey valkey-cli ping | grep -q PONG && ok "valkey PING" || fail "valkey"

PG_USER="$(docker compose exec -T postgres printenv POSTGRES_USER | tr -d '\r')"
PG_DB="$(docker compose exec -T postgres printenv POSTGRES_DB | tr -d '\r')"
docker compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" -tAc "SELECT to_regclass('public.app_user')" | grep -q app_user \
  && ok "postgres app_user table" || fail "app_user missing — run scripts/bootstrap_local.sh"

curl_ok "http://127.0.0.1:3000/login"

if [[ -z "$PASSWORD" ]]; then
  echo "[smoke] SKIP: login API (set AMS_LOCAL_DEV_PASSWORD to test auth)"
  exit 0
fi

COOKIE_JAR="$(mktemp)"
trap 'rm -f "$COOKIE_JAR"' EXIT

STATUS=$(curl -s -o /tmp/smoke-login.json -w '%{http_code}' --max-time 15 \
  -c "$COOKIE_JAR" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" \
  http://127.0.0.1:3000/api/auth/login)
[[ "$STATUS" == "200" ]] && ok "POST /api/auth/login → 200" || fail "POST /api/auth/login → $STATUS"

STATUS=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -b "$COOKIE_JAR" http://127.0.0.1:3000/overview)
[[ "$STATUS" == "200" ]] && ok "GET /overview (authenticated) → 200" || fail "GET /overview → $STATUS"

STATUS=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -b "$COOKIE_JAR" http://127.0.0.1:3000/api/metrics/projects)
[[ "$STATUS" == "200" ]] && ok "GET /api/metrics/projects → 200" || fail "GET /api/metrics/projects → $STATUS"

echo "[smoke] all required checks passed"
