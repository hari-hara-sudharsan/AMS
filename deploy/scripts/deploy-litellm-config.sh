#!/usr/bin/env bash
#
# deploy-gateway.sh — push the LiteLLM proxy config to the remote VM and restart.
#
# Deploys gateway/proxy_config.remote.yaml -> /opt/litellm-proxy/config.yaml on the
# Azure VM "litellm-proxy-vm" (resource group AGENT-ECONOMICS), then restarts the
# stock litellm-database container and runs a health check.
#
# The config is base64-encoded and shipped via `az vm run-command invoke`, so no
# SSH key or open SSH port is required.
#
# Prereqs:
#   - Azure CLI installed and logged in (`az login`)
#   - Access to the AGENT-ECONOMICS resource group
#
# Usage:
#   ./deploy-gateway.sh
#
set -euo pipefail

# --- Configuration -----------------------------------------------------------
RESOURCE_GROUP="AGENT-ECONOMICS"
VM_NAME="litellm-proxy-vm"
CONTAINER_NAME="litellm-proxy"
REMOTE_DIR="/opt/litellm-proxy"
REMOTE_CONFIG="$REMOTE_DIR/config.yaml"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
LOCAL_CONFIG="$REPO_ROOT/services/gateway/proxy_config.remote.yaml"

# --- Preflight checks --------------------------------------------------------
if ! command -v az >/dev/null 2>&1; then
    echo "❌ Azure CLI (az) not found. Install: brew install azure-cli" >&2
    exit 1
fi

if ! az account show >/dev/null 2>&1; then
    echo "🔐 Not logged into Azure. Launching 'az login'..."
    az login >/dev/null
fi

if [ ! -f "$LOCAL_CONFIG" ]; then
    echo "❌ Local config not found: $LOCAL_CONFIG" >&2
    exit 1
fi

echo "📦 Deploying LiteLLM gateway config"
echo "   Local : $LOCAL_CONFIG"
echo "   Remote: $VM_NAME:$REMOTE_CONFIG (rg: $RESOURCE_GROUP)"

# Base64-encode the config (portable across macOS/Linux; strip newlines).
CFG_B64="$(base64 < "$LOCAL_CONFIG" | tr -d '\n')"

# --- Remote deploy: backup -> write -> restart -> health ---------------------
REMOTE_SCRIPT="set -e
cd '$REMOTE_DIR'
# Backup the current config
sudo cp config.yaml \"config.yaml.bak.\$(date +%Y%m%d%H%M%S)\"
# Write the new config from base64
echo '$CFG_B64' | base64 -d | sudo tee config.yaml >/dev/null
echo '--- new config head ---'
sudo head -3 config.yaml
# Restart the container (compose plugin is not present on this VM)
echo '--- restarting ---'
sudo docker restart '$CONTAINER_NAME'
# Wait for the proxy to finish booting (DB sync + model load)
for i in \$(seq 1 30); do
  sleep 4
  if curl -fsS http://localhost:4000/health/liveliness >/dev/null 2>&1; then
    echo \"--- healthy after ~\$((i*4))s ---\"
    sudo docker ps --filter name='$CONTAINER_NAME' --format '{{.Names}} {{.Status}}'
    curl -fsS http://localhost:4000/health/liveliness; echo
    exit 0
  fi
done
echo '❌ Proxy did not become healthy in time. Recent logs:'
sudo docker logs --tail 30 '$CONTAINER_NAME' 2>&1
exit 1"

echo "🚀 Running remote deploy via az vm run-command..."
RESULT="$(az vm run-command invoke \
    --resource-group "$RESOURCE_GROUP" \
    --name "$VM_NAME" \
    --command-id RunShellScript \
    --scripts "$REMOTE_SCRIPT" \
    --query "value[0].message" -o tsv 2>&1)"

echo "----------------------------------------"
echo "$RESULT"
echo "----------------------------------------"

if echo "$RESULT" | grep -q "I'm alive!"; then
    SERVER_IP="$(az vm list -d --query "[?name=='$VM_NAME'].publicIps | [0]" -o tsv 2>/dev/null || echo '')"
    echo "✅ Deploy complete — LiteLLM proxy restarted and healthy."
    [ -n "$SERVER_IP" ] && echo "🧪 Test: curl http://$SERVER_IP:4000/health/liveliness"
else
    echo "⚠️  Deploy finished but health check was not confirmed. Review output above." >&2
    exit 1
fi
