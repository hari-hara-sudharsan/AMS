#!/usr/bin/env bash
# run-example-agents.sh — runs the example domain workloads once, on the VM.
# Invoked daily by the aep-example-agents.timer/.service systemd pair.
#
# Each workload is `examples/<name>/run_workload.py`, a uv-workspace member that
# loads env from the repo-root .env (same file deploy.sh renders from Key Vault),
# so LITELLM_URL / LITELLM_MASTER_KEY / GEMINI_API_KEY etc. are already in place.


set -uo pipefail

APP_DIR="/opt/aep"
cd "$APP_DIR"

export PATH="$HOME/.local/bin:$PATH"   # uv installs here via astral.sh installer

log() { echo "[$(date -u +%H:%M:%S)] $*"; }

AGENTS=(
  insurance-claims-agent-openai:run_workload.py
  manufacturing-ops-agent-openai:run_workload.py
  patient-care-agent-adk:run_workload.py
  retail-banking-agent-openai:run_workload.py
  sales-deal-intel-agent-langchain:run_demo.py
)

fail=0
for entry in "${AGENTS[@]}"; do
  agent="${entry%%:*}"
  entrypoint="${entry##*:}"
  dir="examples/$agent"
  if [ ! -f "$dir/$entrypoint" ]; then
    log "SKIP $agent (no $entrypoint at $dir)"
    continue
  fi
  log "RUN  $agent"
  if uv run --directory "$dir" python "$entrypoint"; then
    log "OK   $agent"
  else
    log "FAIL $agent"
    fail=1
  fi
done

exit $fail
