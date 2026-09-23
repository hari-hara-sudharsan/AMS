#!/usr/bin/env bash
# dev.sh — start/stop/restart AEP services locally (no Docker)
#
# Usage:
#   ./dev.sh start [service|all]   Start all services, or one by name
#   ./dev.sh stop  [service|all]   Stop all services, or one by name
#   ./dev.sh restart [service|all] Restart all or one service
#   ./dev.sh status                Show running/stopped state
#   ./dev.sh logs <service>        Tail logs for a service
#   ./dev.sh open [service]        Open service URL in browser
#
# Services (local only — gateway runs on remote VM, not started here):
#   economics      Economics service   :8001
#   aie            Action-item engine  :8002
#   control-plane  Control plane API   :8003
#   compressor     LLMLingua-2         :8004
#   dashboard      Next.js dashboard   :3000
#
# Gateway: set AEP_GATEWAY_URL in services/gateway/.env to point to the remote
#          LiteLLM server. Run ./dev.sh start gateway only if running locally
#          (requires the gateway venv and all callbacks to be installed).
#
# Env: loaded from services/gateway/.env (override: AEP_ENV_FILE=/path ./dev.sh)

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGS_DIR="$REPO_ROOT/.dev-logs"
PIDS_DIR="$REPO_ROOT/.dev-pids"
ENV_FILE="${AEP_ENV_FILE:-$REPO_ROOT/services/gateway/.env}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; RESET='\033[0m'

log()  { echo -e "${CYAN}[aep]${RESET} $*"; }
ok()   { echo -e "${GREEN}[ ok]${RESET} $*"; }
warn() { echo -e "${YELLOW}[warn]${RESET} $*"; }
err()  { echo -e "${RED}[ err]${RESET} $*" >&2; }

mkdir -p "$LOGS_DIR" "$PIDS_DIR"

# Gateway is excluded from local dev — it runs on the remote server.
# All other services run locally. Use ./dev.sh start gateway to override.
ALL_SVCS="economics aie control-plane compressor dashboard"
ALL_SVCS_WITH_GATEWAY="gateway economics aie control-plane compressor dashboard"

_svc_port() {
    case "$1" in
        gateway)        echo 4000 ;;
        economics)      echo 8001 ;;
        aie)            echo 8002 ;;
        control-plane)  echo 8003 ;;
        compressor)     echo 8004 ;;
        dashboard)      echo 3000 ;;
    esac
}

_svc_dir() {
    case "$1" in
        gateway)        echo "services/gateway" ;;
        economics)      echo "services/economics" ;;
        aie)            echo "services/action-item-engine" ;;
        control-plane)  echo "services/control-plane" ;;
        compressor)     echo "services/compressor" ;;
        dashboard)      echo "apps/dashboard" ;;
    esac
}

_svc_cmd() {
    local envflag="--env-file $ENV_FILE"
    case "$1" in
        gateway)
            # litellm proxy — reads proxy_config.yaml from the gateway dir
            echo "uv run $envflag litellm --config proxy_config.yaml --port 4000"
            ;;
        economics)
            echo "uv run $envflag uvicorn main:app --port 8001 --reload"
            ;;
        aie)
            echo "uv run $envflag uvicorn main:app --port 8002 --reload"
            ;;
        control-plane)
            echo "uv run $envflag uvicorn main:app --port 8003 --reload"
            ;;
        compressor)
            echo "uv run --no-sync $envflag uvicorn main:app --port 8004"
            ;;
        dashboard)
            echo "pnpm dev"
            ;;
    esac
}

_svc_url() {
    local port
    port=$(_svc_port "$1")
    case "$1" in
        dashboard)      echo "http://localhost:$port" ;;
        *)              echo "http://localhost:$port/health" ;;
    esac
}

_svc_log() { echo "$LOGS_DIR/$1.log"; }
_svc_pid() { echo "$PIDS_DIR/$1.pid"; }

# ---------------------------------------------------------------------------
load_env() {
    if [[ -f "$ENV_FILE" ]]; then
        log "Loading env from $ENV_FILE"
        # shellcheck disable=SC1090
        set -a
        # shellcheck disable=SC1090
        source <(grep -v '^#' "$ENV_FILE" | grep -v '^$')
        set +a
    else
        warn "No env file at $ENV_FILE — set AEP_ENV_FILE or create services/gateway/.env"
    fi
}

_pid_of() {
    local pidfile
    pidfile=$(_svc_pid "$1")
    [[ -f "$pidfile" ]] && cat "$pidfile" || echo ""
}

_is_running() {
    local pid
    pid=$(_pid_of "$1")
    [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

_stale_pid() {
    local pidfile
    pidfile=$(_svc_pid "$1")
    if [[ -f "$pidfile" ]]; then
        local pid
        pid=$(cat "$pidfile")
        ! kill -0 "$pid" 2>/dev/null
    else
        return 1
    fi
}

_free_port() {
    local port="$1"
    local pid
    if command -v lsof &>/dev/null; then
        pid=$(lsof -ti:"$port" 2>/dev/null | head -1 || true)
        if [[ -n "$pid" ]]; then
            warn "Port $port in use by pid $pid — killing"
            kill -9 "$pid" 2>/dev/null || true
            sleep 0.5
        fi
    elif command -v fuser &>/dev/null; then
        fuser -k "$port/tcp" 2>/dev/null || true
        sleep 0.5
    fi
}

_run_migrations() {
    local dir="$REPO_ROOT/services/control-plane"
    if [[ ! -d "$dir/migrations/versions" ]]; then
        warn "control-plane: no migrations/versions — skipping"
        return
    fi
    log "control-plane: running alembic migrations..."
    (
        cd "$dir"
        uv run --env-file "$ENV_FILE" alembic -c migrations/alembic.ini upgrade head \
            >>"$LOGS_DIR/control-plane-migrate.log" 2>&1
    ) && ok "control-plane: migrations done" \
      || warn "control-plane: migrations failed — check .dev-logs/control-plane-migrate.log"
}

# ---------------------------------------------------------------------------
_start_one() {
    local name="$1"
    local dir="$REPO_ROOT/$(_svc_dir "$name")"
    local logfile pidfile port cmd
    logfile=$(_svc_log "$name")
    pidfile=$(_svc_pid "$name")
    port=$(_svc_port "$name")
    cmd=$(_svc_cmd "$name")

    if _is_running "$name"; then
        ok "$name already running (pid $(_pid_of "$name"))"
        return
    fi

    if _stale_pid "$name"; then rm -f "$pidfile"; fi
    _free_port "$port"

    if [[ ! -d "$dir" ]]; then
        err "$name: $dir not found — skipping"
        return
    fi

    [[ "$name" == "control-plane" ]] && _run_migrations

    log "Starting $name on :$port..."

    (
        cd "$dir"
        eval "$cmd" >>"$logfile" 2>&1
    ) &
    local pid=$!
    echo "$pid" >"$pidfile"

    local deadline=$(( SECONDS + 15 ))
    while (( SECONDS < deadline )); do
        sleep 0.5
        if ! kill -0 "$pid" 2>/dev/null; then
            err "$name failed — check $logfile"
            rm -f "$pidfile"
            return 1
        fi
        if (echo >/dev/tcp/localhost/"$port") 2>/dev/null; then
            ok "$name started (pid $pid, :$port)"
            return
        fi
    done

    if kill -0 "$pid" 2>/dev/null; then
        ok "$name started (pid $pid) — :$port not yet open (still loading)"
    else
        err "$name failed — check $logfile"
        rm -f "$pidfile"
    fi
}

cmd_start() {
    load_env
    local svcs="${*:-$ALL_SVCS}"
    # Warn when no explicit service arg — remind about remote gateway
    if [[ -z "$*" ]]; then
        warn "Gateway not started locally — it runs on the remote server."
        warn "Set AEP_GATEWAY_URL in services/gateway/.env to point to the remote LiteLLM instance."
        warn "To start the gateway locally: ./dev.sh start gateway"
        echo ""
    fi
    for name in $svcs; do
        _validate_name "$name" && _start_one "$name"
    done
}

# ---------------------------------------------------------------------------
_stop_one() {
    local name="$1"
    local pidfile port
    pidfile=$(_svc_pid "$name")
    port=$(_svc_port "$name")

    if ! _is_running "$name"; then
        if _stale_pid "$name"; then rm -f "$pidfile"; fi
        warn "$name is not running"
        return
    fi

    local pid
    pid=$(_pid_of "$name")
    log "Stopping $name (pid $pid)..."
    kill "$pid" 2>/dev/null || true

    local deadline=$(( SECONDS + 5 ))
    while kill -0 "$pid" 2>/dev/null && (( SECONDS < deadline )); do
        sleep 0.3
    done

    if kill -0 "$pid" 2>/dev/null; then
        warn "$name didn't stop gracefully — killing"
        kill -9 "$pid" 2>/dev/null || true
    fi

    _free_port "$port"
    rm -f "$pidfile"
    ok "$name stopped"
}

cmd_stop() {
    local svcs="${*:-$ALL_SVCS}"
    local reversed=""
    for name in $svcs; do
        reversed="$name $reversed"
    done
    for name in $reversed; do
        _validate_name "$name" && _stop_one "$name"
    done
}

# ---------------------------------------------------------------------------
cmd_restart() {
    load_env
    local svcs="${*:-$ALL_SVCS}"
    local reversed=""
    for name in $svcs; do
        reversed="$name $reversed"
    done
    for name in $reversed; do
        _validate_name "$name" && _stop_one "$name"
    done
    for name in $svcs; do
        _validate_name "$name" && _start_one "$name"
    done
}

# ---------------------------------------------------------------------------
cmd_status() {
    echo ""
    printf "${BOLD}%-18s %-6s %-12s %s${RESET}\n" "SERVICE" "PORT" "STATUS" "PID"
    printf '%s\n' "────────────────────────────────────────────"
    for name in $ALL_SVCS_WITH_GATEWAY; do
        local port pid="" status=""
        port=$(_svc_port "$name")
        if _is_running "$name"; then
            pid=$(_pid_of "$name")
            status="${GREEN}running${RESET}"
        elif _stale_pid "$name"; then
            local pf
            pf=$(_svc_pid "$name")
            pid=$(cat "$pf")
            status="${YELLOW}stale${RESET}"
        else
            status="${RED}stopped${RESET}"
        fi
        printf "%-18s :%-5s %-22b %s\n" "$name" "$port" "$status" "$pid"
    done
    echo ""
}

# ---------------------------------------------------------------------------
cmd_logs() {
    local name="${1:-}"
    if [[ -z "$name" ]]; then
        err "Usage: $0 logs <service>"
        echo "  Valid services: $ALL_SVCS_WITH_GATEWAY"
        exit 1
    fi
    _validate_name "$name"
    local logfile
    logfile=$(_svc_log "$name")
    if [[ ! -f "$logfile" ]]; then
        warn "No log file yet for $name ($logfile)"
        exit 0
    fi
    log "Tailing $logfile  (Ctrl+C to stop)"
    tail -f "$logfile"
}

# ---------------------------------------------------------------------------
cmd_open() {
    local name="${1:-dashboard}"
    _validate_name "$name"
    local url
    url=$(_svc_url "$name")
    log "Opening $name → $url"
    if command -v open &>/dev/null; then
        open "$url"
    elif command -v xdg-open &>/dev/null; then
        xdg-open "$url"
    else
        warn "Cannot open browser — visit $url manually"
    fi
}

# ---------------------------------------------------------------------------
_validate_name() {
    local name="$1"
    for svc in $ALL_SVCS_WITH_GATEWAY; do
        [[ "$svc" == "$name" ]] && return 0
    done
    err "Unknown service: $name"
    echo "  Valid services: $ALL_SVCS_WITH_GATEWAY"
    exit 1
}

cmd_help() {
    echo ""
    echo -e "${BOLD}AEP local dev manager${RESET}"
    echo ""
    echo "  ./dev.sh start [service]     Start all or one service"
    echo "  ./dev.sh stop  [service]     Stop all or one service"
    echo "  ./dev.sh restart [service]   Restart all or one service"
    echo "  ./dev.sh status              Show all service states"
    echo "  ./dev.sh logs  <service>     Tail logs for a service"
    echo "  ./dev.sh open  [service]     Open in browser (default: dashboard)"
    echo ""
    printf "  %-18s %-6s %s\n" "SERVICE" "PORT" "NOTES"
    printf "  %-18s %-6s %s\n" "───────────────" "────" "─────"
    printf "  %-18s %-6s %s\n" "gateway"        ":4000" "REMOTE — not started by default; set AEP_GATEWAY_URL in .env"
    printf "  %-18s %-6s %s\n" "economics"      ":8001" "Economics service"
    printf "  %-18s %-6s %s\n" "aie"            ":8002" "Action-item engine"
    printf "  %-18s %-6s %s\n" "control-plane"  ":8003" "Control plane API"
    printf "  %-18s %-6s %s\n" "compressor"     ":8004" "LLMLingua-2 compressor"
    printf "  %-18s %-6s %s\n" "dashboard"      ":3000" "Next.js dashboard"
    echo ""
    echo "  Env file:  $ENV_FILE"
    echo "             (override: AEP_ENV_FILE=/path/to/.env ./dev.sh ...)"
    echo "  Logs:      $LOGS_DIR"
    echo "  PIDs:      $PIDS_DIR"
    echo ""
}

# ---------------------------------------------------------------------------
CMD="${1:-help}"
shift || true

ARGS=""
for a in "$@"; do
    if [[ "$a" == "all" ]]; then
        ARGS="$ARGS $ALL_SVCS"
    else
        ARGS="$ARGS $a"
    fi
done
ARGS="${ARGS# }"

case "$CMD" in
    start)            cmd_start   $ARGS ;;
    stop)             cmd_stop    $ARGS ;;
    restart)          cmd_restart $ARGS ;;
    status)           cmd_status ;;
    logs)             cmd_logs    $ARGS ;;
    open)             cmd_open    $ARGS ;;
    help|-h|--help)   cmd_help ;;
    *)
        err "Unknown command: $CMD"
        cmd_help
        exit 1
        ;;
esac
