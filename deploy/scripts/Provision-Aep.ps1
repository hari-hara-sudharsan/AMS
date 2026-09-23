<#
.SYNOPSIS
  Provision the AEP secure stack into the agent-economics resource group (East US).

.DESCRIPTION
  One-shot, idempotent-ish provisioning for the build-on-VM design:
    1. Ensures the agent-economics RG (East US).
    2. Deploys deploy/infra/main.bicep (VNet + NSGs + NAT + Key Vault + private
       endpoints + hardened VM + Application Gateway WAF_v2 with the public DNS
       label that becomes the client URL).
    3. Seeds Key Vault secrets the VM reads at deploy time.
    4. Prints the generated GitHub deploy public key to add to the repo, and the
       client frontend URL.

  Everything is created NEW in agent-economics. GitHub wiring (Deploy key, Actions
  variables/secrets) is done by you — this script tells you exactly what to paste.

.NOTES
  Run from the repo root. Requires: az CLI (logged in), the target subscription.
#>
[CmdletBinding()]
param(
  [string] $ResourceGroup = 'agent-economics',
  [string] $Location      = 'eastus',
  [string] $SubscriptionId = '5abba827-2909-42b3-9526-76435cb101e9',  # Retail Biz Observability
  [string] $FrontendDnsLabel = 'agent-economics-dashboard',
  # Path to an SSH public key for VM admin (via Bastion). If omitted, one is generated.
  [string] $SshPublicKeyPath = ''
)

$ErrorActionPreference = 'Stop'
function Step($m) { Write-Host "`n=== $m ===" -ForegroundColor Cyan }

az account set --subscription $SubscriptionId

Step "1. Resource group ($ResourceGroup, $Location)"
az group create -n $ResourceGroup -l $Location --output none

Step "2. VM admin SSH key"
if (-not $SshPublicKeyPath) {
  $SshPublicKeyPath = Join-Path $PSScriptRoot 'aep-vm-admin.pub'
  $priv = Join-Path $PSScriptRoot 'aep-vm-admin'
  if (-not (Test-Path $SshPublicKeyPath)) {
    ssh-keygen -t ed25519 -N '""' -C 'aep-vm-admin' -f $priv
    Write-Host "Generated admin keypair. PRIVATE key (keep safe): $priv" -ForegroundColor Yellow
  }
}
$sshPub = (Get-Content $SshPublicKeyPath -Raw).Trim()

Step "3. Deploy infrastructure (Bicep)"
$bicep = Join-Path $PSScriptRoot '..\infra\main.bicep'
$deployName = "aep-infra-$(Get-Date -Format yyyyMMddHHmmss)"
az deployment group create `
  -g $ResourceGroup `
  -n $deployName `
  -f $bicep `
  -p sshPublicKey="$sshPub" frontendDnsLabel="$FrontendDnsLabel" `
  --output none

$out = az deployment group show -g $ResourceGroup -n $deployName --query properties.outputs -o json | ConvertFrom-Json
$kvUri    = $out.keyVaultUri.value
$kvName   = ([uri]$kvUri).Host.Split('.')[0]
$frontend = $out.frontendUrl.value
$vmIp     = $out.vmPrivateIp.value
$vmPrincipal = $out.vmPrincipalId.value

Step "4. Seed Key Vault secrets ($kvName)"
# Fill these from your ROTATED credentials (see plan §4.2). Empty values are skipped.
$secrets = [ordered]@{
  'LITELLM-MASTER-KEY'    = $env:AEP_LITELLM_MASTER_KEY
  'LITELLM-URL'           = $env:AEP_LITELLM_URL
  'LANGFUSE-PUBLIC-KEY'   = $env:AEP_LANGFUSE_PUBLIC_KEY
  'LANGFUSE-SECRET-KEY'   = $env:AEP_LANGFUSE_SECRET_KEY
  'LANGFUSE-HOST'         = $env:AEP_LANGFUSE_HOST
  'DATABASE-URL'          = $env:AEP_DATABASE_URL
  'GEMINI-API-KEY'        = $env:AEP_GEMINI_API_KEY
  'GEMINI-MODEL'          = $env:AEP_GEMINI_MODEL
  'AEP-API-KEY'           = $env:AEP_API_KEY
  'AEP-MASTER-KEY'        = $env:AEP_MASTER_KEY
  'AEP-CONTROL-PLANE-KEY' = $env:AEP_CONTROL_PLANE_KEY
  'KNOWN-PROJECTS'        = $env:AEP_KNOWN_PROJECTS
  'KNOWN-FEATURES'        = $env:AEP_KNOWN_FEATURES
}
foreach ($k in $secrets.Keys) {
  $v = $secrets[$k]
  if ([string]::IsNullOrWhiteSpace($v)) { Write-Host "  skip  $k (set env AEP_* to seed)" -ForegroundColor DarkGray; continue }
  az keyvault secret set --vault-name $kvName -n $k --value $v --output none
  Write-Host "  set   $k" -ForegroundColor Green
}

Step "DONE"
Write-Host "Client frontend URL : $frontend" -ForegroundColor Green
Write-Host "VM private IP       : $vmIp"
Write-Host ""
Write-Host "ADMIN COMMAND (role assignment — needs roleAssignments/write):" -ForegroundColor Yellow
Write-Host "  az role assignment create \`"
Write-Host "    --assignee-object-id $vmPrincipal --assignee-principal-type ServicePrincipal \`"
Write-Host "    --role 'Key Vault Secrets User' \`"
Write-Host "    --scope $((az keyvault show -n $kvName --query id -o tsv))"
Write-Host ""
Write-Host "NEXT (GitHub — you do this):" -ForegroundColor Yellow
Write-Host "  1. On the VM (via Bastion):  sudo cat /opt/aep-deploy-key.pub"
Write-Host "     Add it to the repo -> Settings -> Deploy keys (READ-ONLY)."
Write-Host "  2. Repo -> Settings -> Secrets and variables -> Actions:"
Write-Host "       Variable  DEPLOY_FUNCTION_URL  = <function URL with ?code=...>"
Write-Host "       Secret    DEPLOY_HMAC_SECRET   = <shared HMAC secret>"
Write-Host "  3. Edit deploy/vm/cloud-init.yaml placeholders before VM create, or"
Write-Host "     set /etc/aep.conf REPO_SSH_URL + KEY_VAULT_NAME=$kvName on the VM."
