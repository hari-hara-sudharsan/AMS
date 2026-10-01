#!/usr/bin/env bash
# up.sh — start the AEP docker compose stack with sane defaults
#
# Usage:
#   bash scripts/up.sh                 # build (if needed) + start detached
#   bash scripts/up.sh --build         # force rebuild all images
#   bash scripts/up.sh --no-wait       # start, don't wait for health
#   bash scripts/up.sh --logs          # start, then follow logs
#   bash scripts/up.sh --down          # stop and remove containers
#   bash scripts/up.sh --status        # show service status, don't start
#   bash scripts/up.sh --restart       # down + up --build
#
# Exits 1 on health-check failure or compose error.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

ENV_FILE=".env"
ENV_EXAMPLE="env.docker.example"

# ── Helpers ────────────────────────────────────────────────────────────────
log()  { printf '\033[1;34m[up]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[up]\033[0m %s\n' "$*" >&2; }
err()  { printf '\033[1;31m[up]\033[0m %s\n' "$*" >&2; }

require_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    err "docker not found in PATH"; exit 2
  fi
  if ! docker info >/dev/null 2>&1; then
    err "docker daemon not reachable (is the Docker app running?)"; exit 2
  fi
}

ensure_env() {
  if [[ ! -f "$ENV_FILE" ]]; then
    if [[ ! -f "$ENV_EXAMPLE" ]]; then
      err "$ENV_EXAMPLE not found — cannot seed .env"; exit 2
    fi
    cp "$ENV_EXAMPLE" "$ENV_FILE"
    warn "no .env found — copied $ENV_EXAMPLE"
    warn "open .env and fill in OPENAI_API_KEY, LANGFUSE_*, AEP_*, etc. before relying on real traffic"
    warn "starting anyway with placeholder values"
  fi
}

# ── Actions ────────────────────────────────────────────────────────────────
do_status() {
  docker compose ps --format "table {{.Service}}\t{{.State}}\t{{.Status}}\t{{.Ports}}"
}

do_down() {
  log "stopping stack"
  docker compose down --remove-orphans
}

do_up() {
  local build_flag=""
  local wait_flag=1
  local logs_flag=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --build)    build_flag="--build"; shift ;;
      --no-wait)  wait_flag=0; shift ;;
      --logs)     logs_flag=1; shift ;;
      *) err "unknown flag: $1"; exit 2 ;;
    esac
  done

  ensure_env
  require_docker

  log "starting stack ${build_flag:+(with rebuild)}"
  # shellcheck disable=SC2086
  docker compose up -d $build_flag

  if [[ $logs_flag -eq 1 ]]; then
    docker compose logs -f
    return
  fi

  if [[ $wait_flag -eq 1 ]]; then
    wait_healthy
  else
    log "skipping health wait (--no-wait)"
  fi

  echo ""
  do_status
}

wait_healthy() {
  log "waiting for services to report healthy (up to 5 min)"

  local services deadline now elapsed
  services=$(docker compose config --services)
  deadline=$(( $(date +%s) + 300 ))

  while :; do
    now=$(date +%s)
    elapsed=$(( now - (deadline - 300) ))
    if (( now > deadline )); then
      err "timeout waiting for services to become healthy after ${elapsed}s"
      err "showing current status:"
      do_status
      err "showing logs for not-yet-healthy services:"
      docker compose ps --format '{{.Service}} {{.Status}}' | awk '$2 !~ /healthy|running/ {print $1}' | while read -r svc; do
        [[ -n "$svc" ]] && docker compose logs --tail=20 "$svc" | sed "s/^/  [$svc] /"
      done
      exit 1
    fi

    local unhealthy=()
    while IFS= read -r svc; do
      [[ -z "$svc" ]] && continue
      # Service is OK if it's "running" (no healthcheck) or "running ... healthy".
      local status
      status=$(docker compose ps --format '{{.Service}} {{.Status}}' | awk -v s="$svc" '$1==s {print $2" "$3" "$4}')
      if ! grep -qE 'healthy|^Up ' <<< "$status"; then
        # 'Up' alone counts as running for services without a healthcheck (e.g. opa with disable:true)
        if ! grep -qE 'Up|healthy' <<< "$status"; then
          unhealthy+=("$svc")
        fi
      fi
    done <<< "$services"

    if [[ ${#unhealthy[@]} -eq 0 ]]; then
      log "all services reporting healthy after ${elapsed}s"
      warn "first-time local login: export AMS_LOCAL_DEV_PASSWORD=... && bash scripts/bootstrap_local.sh"
      warn "  (PowerShell: \$env:AMS_LOCAL_DEV_PASSWORD='...'; .\\scripts\\bootstrap_local.ps1)"
      return 0
    fi

    sleep 5
  done
}

# ── Entry point ────────────────────────────────────────────────────────────
action="${1:-up}"
shift || true

case "$action" in
  up)      do_up "$@" ;;
  --build) do_up --build "$@" ;;
  --down)  do_down ;;
  --status) do_status ;;
  --restart)
    do_down
    do_up --build
    ;;
  --logs)
    ensure_env
    require_docker
    docker compose logs -f
    ;;
  -h|--help)
    sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    ;;
  *)
    err "unknown command: $action (try --help)"
    exit 2
    ;;
esac
