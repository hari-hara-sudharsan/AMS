#!/usr/bin/env bash
# deploy-to-vm.sh — deploy AEP to an Azure VM using az vm run-command (no SSH needed)
#
# The script reads your local .env file and ships all values to the VM,
# so the VM always runs with up-to-date config regardless of what's on disk there.
#
# Usage:
#   bash scripts/deploy-to-vm.sh --pat <github-pat> [OPTIONS]
#
# Options:
#   -p, --pat             GitHub PAT (required — for private repo pull)
#   -e, --env-file        Path to .env file to ship  (default: .env in repo root)
#   -g, --resource-group  Azure resource group        (default: AGENT-ECONOMICS)
#   -n, --vm-name         Azure VM name               (default: aep-services-vm)
#   -r, --repo            Git repo HTTPS URL          (default: detected from git remote)
#   -b, --branch          Git branch to deploy        (default: deploy/main)
#
# Examples:
#   bash scripts/deploy-to-vm.sh --pat ghp_xxxx
#   bash scripts/deploy-to-vm.sh --pat ghp_xxxx --branch deploy/feature-xyz
#   bash scripts/deploy-to-vm.sh --pat ghp_xxxx --env-file /path/to/my.env

set -euo pipefail

# ── Defaults ──────────────────────────────────────────────────────────────────
RESOURCE_GROUP="AGENT-ECONOMICS"
VM_NAME="aep-services-vm"
BRANCH="deploy/main"
REPO_DIR="agent-economics-platform"
DEPLOY_DIR="/home/azureuser/$REPO_DIR"
PAT=""
ENV_FILE="$(git rev-parse --show-toplevel 2>/dev/null || echo .)/.env"
REPO_URL=$(git remote get-url origin 2>/dev/null || echo "")

# ── Argument parsing ───────────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case $1 in
    -p|--pat)            PAT="$2";             shift 2 ;;
    -e|--env-file)       ENV_FILE="$2";        shift 2 ;;
    -g|--resource-group) RESOURCE_GROUP="$2";  shift 2 ;;
    -n|--vm-name)        VM_NAME="$2";         shift 2 ;;
    -r|--repo)           REPO_URL="$2";        shift 2 ;;
    -b|--branch)         BRANCH="$2";          shift 2 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

# ── Validate ───────────────────────────────────────────────────────────────────
if [[ -z "$PAT" ]]; then
  echo "ERROR: GitHub PAT required. Pass it with --pat <token>"
  exit 1
fi
if [[ -z "$REPO_URL" ]]; then
  echo "ERROR: Could not detect repo URL. Pass it with --repo <url>"
  exit 1
fi
if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: .env file not found at: $ENV_FILE"
  echo "  Copy the example and fill in your values:"
  echo "    cp env.docker.example .env"
  exit 1
fi

# ── Build authenticated repo URL ───────────────────────────────────────────────
REPO_URL_WITH_PAT=$(echo "$REPO_URL" | sed 's|https://|https://'"$PAT"'@|')

# ── Read and encode .env ───────────────────────────────────────────────────────
# Strip comments and blank lines, then base64-encode so special characters
# (passwords with $, @, /, etc.) survive being embedded in the shell script string.
ENV_CONTENT=$(grep -v '^\s*#' "$ENV_FILE" | grep -v '^\s*$' | base64 | tr -d '\n')

echo ""
echo "═══════════════════════════════════════════════════"
echo "  AEP Deploy (az run-command)"
echo "  Resource Group : $RESOURCE_GROUP"
echo "  VM             : $VM_NAME"
echo "  Repo           : $REPO_URL"
echo "  Branch         : $BRANCH"
echo "  Env file       : $ENV_FILE"
echo "  Env vars       : $(grep -v '^\s*#' "$ENV_FILE" | grep -v '^\s*$' | wc -l | tr -d ' ') vars"
echo "═══════════════════════════════════════════════════"
echo ""
echo "Sending deploy command to VM (this takes a few minutes)..."
echo ""

az vm run-command invoke \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --command-id RunShellScript \
  --scripts "
set -e
export HOME=/home/azureuser
REPO_URL_WITH_PAT='$REPO_URL_WITH_PAT'
BRANCH='$BRANCH'
DEPLOY_DIR='$DEPLOY_DIR'
ENV_B64='$ENV_CONTENT'

echo ''
echo '── [1/5] Sync repository ─────────────────────────'
git config --global --add safe.directory \"\$DEPLOY_DIR\"
chown -R azureuser:azureuser \"\$DEPLOY_DIR\" 2>/dev/null || true
if [ -d \"\$DEPLOY_DIR/.git\" ]; then
  cd \"\$DEPLOY_DIR\"
  echo 'Repo exists — updating and switching branch'
  git remote set-url origin \"\$REPO_URL_WITH_PAT\"
  git fetch origin
  git checkout \"\$BRANCH\"
  git reset --hard \"origin/\$BRANCH\"
else
  echo 'Cloning repo'
  git clone --branch \"\$BRANCH\" \"\$REPO_URL_WITH_PAT\" \"\$DEPLOY_DIR\"
  cd \"\$DEPLOY_DIR\"
fi

echo ''
echo '── [2/5] Write .env from local config ────────────'
cd \"\$DEPLOY_DIR\"
echo \"\$ENV_B64\" | base64 -d > .env
echo \".env written (lines: \$(wc -l < .env))\"

echo ''
echo '── [3/5] Build images ────────────────────────────'
docker compose build

echo ''
echo '── [4/5] Start containers ────────────────────────'
docker compose up -d

echo ''
echo '── [5/5] Status ──────────────────────────────────'
docker compose ps

echo ''
echo '── Recent logs (last 5 lines each) ──────────────'
for svc in economics action-item-engine control-plane dashboard opa; do
  echo \"  [\$svc]\"
  docker compose logs \"\$svc\" --tail=5 2>/dev/null || true
  echo ''
done

echo '═══════════════════════════════════════════════════'
echo 'Deploy complete'
echo '═══════════════════════════════════════════════════'
" \
  --query "value[0].message" \
  --output tsv
