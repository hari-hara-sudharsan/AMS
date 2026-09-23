#!/usr/bin/env bash
# ==============================================================================
# grant-aep-vm-deployer-role.sh
# Grants the aep-vm system-assigned managed identity the MINIMUM rights to
# create/update Azure Container Apps and deploy them into the aep-aca-env
# environment in resource group "agent-economics".
#
# This is what the webhook deploy (deploy/vm/deploy.sh, frontend step §4b) needs
# so its `az containerapp update -n agent-economics-dashboard ...` call — run as
# the VM managed identity — can roll the dashboard image automatically.
#
# Run as a user with Owner or User Access Administrator on the resource group
# (custom role creation requires Microsoft.Authorization/roleDefinitions/write).
#
#   az login
#   az account set --subscription 5abba827-2909-42b3-9526-76435cb101e9
#   ./grant-aep-vm-deployer-role.sh
# ==============================================================================
set -euo pipefail

# ── Config ────────────────────────────────────────────────────────────────────
SUBSCRIPTION_ID="5abba827-2909-42b3-9526-76435cb101e9"   # Retail Biz Observability
RESOURCE_GROUP="agent-economics"
ROLE_NAME="AEP Container Apps Deployer"
# Object (principal) ID of aep-vm's system-assigned managed identity:
MI_OBJECT_ID="e0db5a09-27b8-4e16-b5ab-c3d7efc69072"

SCOPE="/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${RESOURCE_GROUP}"

# ── 1. Create (or update) the least-privilege custom role ─────────────────────
ROLE_DEF_FILE="$(mktemp)"
trap 'rm -f "$ROLE_DEF_FILE"' EXIT

cat > "$ROLE_DEF_FILE" <<EOF
{
  "Name": "${ROLE_NAME}",
  "IsCustom": true,
  "Description": "Minimal rights to create/update Azure Container Apps and deploy them into the aep-aca-env environment in RG ${RESOURCE_GROUP}.",
  "Actions": [
    "Microsoft.App/containerApps/read",
    "Microsoft.App/containerApps/write",
    "Microsoft.App/managedEnvironments/read",
    "Microsoft.App/managedEnvironments/join/action"
  ],
  "NotActions": [],
  "DataActions": [],
  "NotDataActions": [],
  "AssignableScopes": [
    "${SCOPE}"
  ]
}
EOF

echo ">> Ensuring custom role '${ROLE_NAME}' exists..."
if az role definition list --name "${ROLE_NAME}" --query "[0].roleName" -o tsv 2>/dev/null | grep -q .; then
  echo "   Role exists - updating definition."
  az role definition update --role-definition "$ROLE_DEF_FILE" -o none
else
  echo "   Creating role."
  az role definition create --role-definition "$ROLE_DEF_FILE" -o none
fi

# ── 2. Assign the role to the managed identity (RG scope) ─────────────────────
echo ">> Assigning '${ROLE_NAME}' to managed identity ${MI_OBJECT_ID} at RG scope..."
az role assignment create \
  --assignee-object-id "${MI_OBJECT_ID}" \
  --assignee-principal-type ServicePrincipal \
  --role "${ROLE_NAME}" \
  --scope "${SCOPE}" \
  -o none || echo "   (assignment may already exist - continuing)"

# ── 3. Verify ─────────────────────────────────────────────────────────────────
echo ">> Current assignments for the identity on ${SCOPE}:"
az role assignment list \
  --assignee "${MI_OBJECT_ID}" \
  --scope "${SCOPE}" \
  -o table

echo ">> Done. Allow 1-2 minutes for RBAC propagation, then re-run the deploy pipeline."
