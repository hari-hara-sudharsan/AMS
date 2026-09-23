#!/usr/bin/env bash
# deploy.sh — runs ON the hardened VM, invoked by the Azure Function deploy bridge
# via `az vm run-command`. Checks out the requested git ref, BUILDS the images on
# the VM, and rolls the compose stack. No inbound network access to the VM is
# required: the Azure fabric delivers this script through the VM agent.
#
# Usage (executed by run-command):
#   bash /opt/aep/deploy.sh <GIT_SHA>
#
# Prerequisites baked by cloud-init:
#   * Docker Engine + compose plugin
#   * Azure CLI, logged in via the VM's system-assigned managed identity
#   * Repo checked out at /opt/aep (origin set to the private repo)
#   * Env: KEY_VAULT_NAME exported in /etc/aep.conf

set -euo pipefail

GIT_REF="${1:?usage: deploy.sh <git-sha>}"
APP_DIR="/opt/aep"
COMPOSE_FILE="$APP_DIR/deploy/vm/docker-compose.secure.yml"
ENV_FILE="$APP_DIR/.env"

# az vm run-command runs with a bare environment (no HOME), which breaks git and
# the az CLI token cache. Pin them so the script is invocation-context agnostic.
export HOME="${HOME:-/root}"
export AZURE_CONFIG_DIR="${AZURE_CONFIG_DIR:-/root/.azure}"

# shellcheck disable=SC1091
source /etc/aep.conf   # provides KEY_VAULT_NAME

log() { echo "[$(date -u +%H:%M:%S)] $*"; }

# Compose helper — repo-root project dir so ./services/... build contexts resolve.
dc() { docker compose -f "$COMPOSE_FILE" --project-directory "$APP_DIR" --env-file "$ENV_FILE" "$@"; }

MANUAL_ENV="/opt/aep-secrets.env"

# ── 1. Authenticate with the managed identity (only needed for Key Vault) ─────
if [ ! -f "$MANUAL_ENV" ]; then
  log "az login (managed identity)"
  az login --identity --output none
fi

# ── 2. Sync source to the requested git ref ───────────────────────────────────
cd "$APP_DIR"
git config --global --add safe.directory "$APP_DIR"
log "fetching git ref $GIT_REF"
git fetch --quiet origin
git checkout --quiet "$GIT_REF"
git reset --hard --quiet "$GIT_REF"

# ── 3. Provision .env ─────────────────────────────────────────────────────────
# Preferred: render from Key Vault (secrets never live on disk in git).
# Fallback: if /opt/aep-secrets.env exists (manually injected, e.g. when Key Vault
# data-plane access is unavailable), use it verbatim. Delete that file to switch
# back to Key Vault.
if [ -f "$MANUAL_ENV" ]; then
  log "using manual env file $MANUAL_ENV (skipping Key Vault)"
  umask 077
  cp "$MANUAL_ENV" "$ENV_FILE"
else
  log "fetching secrets from Key Vault: $KEY_VAULT_NAME"
  kv() { az keyvault secret show --vault-name "$KEY_VAULT_NAME" -n "$1" --query value -o tsv; }

  umask 077
  cat > "$ENV_FILE" <<EOF
LITELLM_MASTER_KEY=$(kv LITELLM-MASTER-KEY)
LITELLM_URL=$(kv LITELLM-URL)
LANGFUSE_PUBLIC_KEY=$(kv LANGFUSE-PUBLIC-KEY)
LANGFUSE_SECRET_KEY=$(kv LANGFUSE-SECRET-KEY)
LANGFUSE_HOST=$(kv LANGFUSE-HOST)
DATABASE_URL=$(kv DATABASE-URL)
GEMINI_API_KEY=$(kv GEMINI-API-KEY)
GEMINI_MODEL=$(kv GEMINI-MODEL)
AEP_API_KEY=$(kv AEP-API-KEY)
AEP_MASTER_KEY=$(kv AEP-MASTER-KEY)
AEP_CONTROL_PLANE_KEY=$(kv AEP-CONTROL-PLANE-KEY)
KNOWN_PROJECTS=$(kv KNOWN-PROJECTS)
KNOWN_FEATURES=$(kv KNOWN-FEATURES)
ACTIVE_PROJECT_IDS=$(kv KNOWN-PROJECTS)
ACTIVE_FEATURES=$(kv KNOWN-FEATURES)
CONTROL_PLANE_URL=${CONTROL_PLANE_URL:-http://10.20.2.4:8003}
ECONOMICS_SERVICE_URL=${ECONOMICS_SERVICE_URL:-http://10.20.2.4:8001}
COMPRESSOR_URL=${COMPRESSOR_URL:-https://aep-model-hub.jollyisland-d470c55e.eastus.azurecontainerapps.io/models/llmlingua2}
EOF
fi
log ".env rendered ($(wc -l < "$ENV_FILE") vars)"

# Load the rendered env into THIS shell too, so the frontend Container App step
# (§4b) can read its guard vars (ACA_DASHBOARD_APP, ACR_LOGIN_SERVER, ACR_PUSH_*).
# The compose stack gets these via --env-file; deploy.sh itself needs them sourced.
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

# ── 4. Build images on the VM + roll the stack ────────────────────────────────
log "building images at $GIT_REF (pulls base images via NAT egress)"
dc build

log "starting stack"
dc up -d --remove-orphans

# ── 4b. Frontend Container App refresh (optional) ─────────────────────────────
# When the dashboard runs as an Azure Container App (pulling from cneplatformacr),
# push the freshly built image and roll the app to this commit. Guarded by env so
# the step is a no-op unless configured:
#   ACA_DASHBOARD_APP   container app name (e.g. agent-economics-dashboard)
#   ACA_DASHBOARD_RG    its resource group (e.g. agent-economics)
#   ACR_LOGIN_SERVER    e.g. cneplatformacr.azurecr.io
#   ACR_PUSH_USER/PASS  ACR admin creds (push needs no ARM role)
# The az containerapp update uses the VM managed identity (needs a Container Apps
# role on the app). All values come from /opt/aep-secrets.env or Key Vault.
if [ -n "${ACA_DASHBOARD_APP:-}" ] && [ -n "${ACR_LOGIN_SERVER:-}" ] && [ -n "${ACR_PUSH_USER:-}" ]; then
  IMG="${ACR_LOGIN_SERVER}/aep-dashboard:${GIT_REF}"
  log "frontend: building $IMG"
  if docker build -t "$IMG" -t "${ACR_LOGIN_SERVER}/aep-dashboard:latest" "$APP_DIR/apps/dashboard" >/dev/null 2>&1; then
    if echo "${ACR_PUSH_PASS:-}" | docker login "$ACR_LOGIN_SERVER" -u "$ACR_PUSH_USER" --password-stdin >/dev/null 2>&1; then
      docker push "$IMG" >/dev/null 2>&1 && log "frontend: pushed $IMG" || log "frontend: push FAILED"
      log "frontend: rolling Container App ${ACA_DASHBOARD_APP}"
      az login --identity --output none 2>/dev/null || true
      az containerapp update -n "$ACA_DASHBOARD_APP" -g "${ACA_DASHBOARD_RG:-agent-economics}" \
        --image "$IMG" --output none 2>/dev/null && log "frontend: Container App updated" \
        || log "frontend: containerapp update FAILED (check VM identity role)"
    else
      log "frontend: docker login to $ACR_LOGIN_SERVER FAILED"
    fi
  else
    log "frontend: dashboard image build FAILED"
  fi
fi

# ── 5. Health checks (backends via host-bound ports; frontend via local) ──────
VM_IP="${VM_PRIVATE_IP:-10.20.2.4}"
log "waiting for health"
sleep 8
fail=0
for svc_port in economics:8001 action-item-engine:8002 control-plane:8003 compressor:8004; do
  name="${svc_port%%:*}"; port="${svc_port##*:}"
  if curl -fsS --max-time 5 -o /dev/null "http://$VM_IP:$port/health" 2>/dev/null; then
    log "OK   backend $svc_port"
  else
    log "WARN backend $svc_port health not confirmed"
  fi
done

# ── 6. Prune dangling images to bound disk use ───────────────────────────────
docker image prune -f >/dev/null 2>&1 || true

log "deploy complete (ref=$GIT_REF)"
exit $fail
