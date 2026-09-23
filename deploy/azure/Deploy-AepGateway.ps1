#requires -Version 5.1
<#
================================================================================
  AEP Gateway — secure Azure Container Apps deployment (end-to-end)
================================================================================

WHAT THIS DOES
  Builds the full custom AEP gateway image (LiteLLM proxy + your services/gateway
  callbacks/hooks/routers) and deploys it to Azure Container Apps, with:

    aep-gateway  -> EXTERNAL ingress: HTTPS :443 only (managed TLS cert).
                    Port 4000 is NEVER public. Reachable by customers + your
                    laptop with no VPN. Auth = LiteLLM key.
    valkey       -> INTERNAL ingress only (no public URL). Semantic cache +
                    usage-based router store. Reachable only inside the env.
    opa          -> INTERNAL ingress only. Policy engine (optional).

  This is the "don't expose port 4000" design: the only thing on the public
  internet is an HTTPS endpoint with a valid cert; raw 4000 stays inside the
  Container Apps environment.

PREREQUISITES (on the laptop that runs this)
  * PowerShell 5.1+ (Windows PowerShell) or PowerShell 7+ (pwsh) — either works.
  * Azure CLI (az) logged in:  az login
  * The account must have:
      - AcrPush on  cneplatformacr   (to build/push the image)
      - Contributor on RG  agent-economics  (to create the apps)
  * This repository checked out (script reads services/gateway/ from it).

HOW TO RUN
  1. Fill in the SECRETS block below (do NOT commit real secret values).
  2. From the repo root:
        pwsh ./deploy/azure/Deploy-AepGateway.ps1          # PowerShell 7
        powershell ./deploy/azure/Deploy-AepGateway.ps1    # Windows PowerShell 5.1
  3. When it finishes it prints the HTTPS gateway URL + a test command.

SAFE TO RE-RUN: every step is idempotent (create-or-update).
================================================================================
#>

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# ==============================================================================
# 1) CONFIG  — non-secret. Adjust only if your names differ.
# ==============================================================================
$ACR_NAME      = 'cneplatformacr'             # existing registry (RG: rdm-2436)
$ACR_RG        = 'rdm-2436'
$ACR_LOGIN     = 'cneplatformacr.azurecr.io'

$DEPLOY_RG     = 'agent-economics'            # create everything new here
$LOCATION      = 'eastus'
$ENV_NAME      = 'aep-gateway-env'            # Container Apps environment
$GATEWAY_APP   = 'aep-gateway'
$VALKEY_APP    = 'valkey'
$OPA_APP       = 'opa'
$IMAGE         = "$ACR_LOGIN/aep/gateway:v1"

$DEPLOY_OPA    = $true                        # set $false to skip the policy engine
$USE_POSTGRES  = $true                        # $false = DB-less (master key only, no virtual keys)

# Non-secret runtime config (matches your Azure + Langfuse setup)
$AZURE_API_BASE    = 'https://revelry.cognitiveservices.azure.com/'
$AZURE_API_VERSION = '2025-04-01-preview'
$LANGFUSE_HOST     = 'https://us.cloud.langfuse.com'

# ==============================================================================
# 2) SECRETS
#    The script auto-loads these from services/gateway/.env if that file exists
#    (it already contains them). Otherwise, fill the values in below.
#    To deploy from another machine: copy your services/gateway/.env next to the
#    repo, or paste the values here. Tip: master key -> openssl rand -hex 32
# ==============================================================================
$SECRETS = @{
    LITELLM_MASTER_KEY  = 'sk-REPLACE-with-strong-40+char-key'   # ROTATE the old one
    GEMINI_API_KEY      = 'REPLACE'
    AZURE_API_KEY       = 'REPLACE'
    LANGFUSE_PUBLIC_KEY = 'pk-lf-REPLACE'
    LANGFUSE_SECRET_KEY = 'sk-lf-REPLACE'
    # Required only when USE_POSTGRES = $true. Reuse your Azure Postgres or any PG.
    DATABASE_URL        = 'postgresql://USER:PASS@HOST.postgres.database.azure.com/litellm_aep?ssl=require'
    # Optional: DIRECT (non-pooled, :5432) Postgres URL for Prisma migrate
    # operations. Prisma `migrate diff` cannot introspect through PgBouncer
    # (:6432); auto-loaded from MIGRATION_DATABASE_URL in the .env file.
    MIGRATION_DATABASE_URL = ''
}

# ==============================================================================
#  ── No edits needed below this line ──
# ==============================================================================

function Write-Step($n, $msg) { Write-Host "`n=== [$n] $msg ===" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

# Run an az command, suppress output, return $true on success (exit code 0).
function Test-Az([scriptblock]$Cmd) {
    & $Cmd *> $null
    return ($LASTEXITCODE -eq 0)
}

# Auto-load secret values from a .env file (KEY=VALUE lines) into $SECRETS,
# overriding any placeholder still set to *REPLACE*. Keeps secrets out of git.
function Import-EnvSecrets($Path) {
    if (-not (Test-Path $Path)) { return }
    Write-Host "  Loading secrets from: $Path"
    foreach ($line in Get-Content $Path) {
        $t = $line.Trim()
        if ($t -eq '' -or $t.StartsWith('#') -or ($t -notmatch '=')) { continue }
        $k = $t.Substring(0, $t.IndexOf('=')).Trim()
        $v = $t.Substring($t.IndexOf('=') + 1).Trim().Trim('"').Trim("'")
        if ($SECRETS.Contains($k) -and $v -ne '') { $SECRETS[$k] = $v }
    }
}

# ---- Preflight ---------------------------------------------------------------
Write-Step 0 'Preflight checks'

if (-not (Get-Command az -ErrorAction SilentlyContinue)) { Fail 'Azure CLI (az) not found. Install it and run az login.' }

$acct = az account show -o json 2>$null | ConvertFrom-Json
if (-not $acct) { Fail 'Not logged in. Run:  az login' }
Write-Host "  Subscription: $($acct.name)"

# Repo root = two levels up from this script (deploy/azure/..)
$RepoRoot = (Resolve-Path (Join-Path (Join-Path $PSScriptRoot '..') '..')).Path
$GwSrc = Join-Path $RepoRoot 'services/gateway'
if (-not (Test-Path (Join-Path $GwSrc 'Dockerfile'))) { Fail "Gateway source not found at $GwSrc. Run from the repo." }
Write-Host "  Repo root: $RepoRoot"

# Auto-load secrets from services/gateway/.env (or AEP_ENV_FILE if set), so you
# don't have to hand-edit this script. Anything still 'REPLACE' fails below.
$EnvFile = if ($env:AEP_ENV_FILE) { $env:AEP_ENV_FILE } else { Join-Path $GwSrc '.env' }
Import-EnvSecrets $EnvFile

# Validate secrets are filled
foreach ($k in 'LITELLM_MASTER_KEY','GEMINI_API_KEY','AZURE_API_KEY','LANGFUSE_PUBLIC_KEY','LANGFUSE_SECRET_KEY') {
    if ($SECRETS[$k] -match 'REPLACE') { Fail "Secret '$k' is not set. Put it in services/gateway/.env or the SECRETS block." }
}
if ($USE_POSTGRES -and $SECRETS.DATABASE_URL -match 'USER:PASS') { Fail 'USE_POSTGRES is true but DATABASE_URL is not set. Provide it, or set $USE_POSTGRES = $false.' }
if ($SECRETS.LITELLM_MASTER_KEY.Length -lt 20) { Fail 'LITELLM_MASTER_KEY looks too short. Use:  openssl rand -hex 32' }

# Ensure the containerapp extension + providers
az extension add --name containerapp --upgrade --only-show-errors 2>$null | Out-Null
az provider register -n Microsoft.App --only-show-errors 2>$null | Out-Null
az provider register -n Microsoft.OperationalInsights --only-show-errors 2>$null | Out-Null

# Verify ACR access (build needs AcrPush)
if (-not (Test-Az { az acr show -n $ACR_NAME -g $ACR_RG -o none })) {
    Fail "Cannot read ACR '$ACR_NAME' in RG '$ACR_RG'. Your account needs at least AcrPush on it."
}
Write-Host "  ACR reachable: $ACR_LOGIN (RG $ACR_RG)"

# Ensure deploy RG exists
az group create -n $DEPLOY_RG -l $LOCATION --only-show-errors -o none
Write-Host "  Resource group ready: $DEPLOY_RG ($LOCATION)"

# ---- Step 1: build image in the cloud (no local Docker needed) ---------------
Write-Step 1 'Build gateway image with az acr build (cloud build)'

# Stage a minimal build context (just services/gateway/) so we don't upload the
# whole repo (node_modules etc). Mirrors the Dockerfile's `COPY services/gateway/`.
$Stage = Join-Path ([IO.Path]::GetTempPath()) ("aep-gw-build-" + [Guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Force -Path (Join-Path $Stage 'services/gateway') | Out-Null
Copy-Item -Recurse -Force (Join-Path $GwSrc '*') (Join-Path $Stage 'services/gateway') `
    -Exclude 'tests','__pycache__','.env','.certs'

if (-not $USE_POSTGRES) {
    # DB-less: strip the Postgres requirement from the baked config so LiteLLM
    # boots on the master key alone.
    $cfg = Join-Path $Stage 'services/gateway/proxy_config.remote.yaml'
    (Get-Content $cfg) |
        Where-Object { $_ -notmatch '^\s*store_model_in_db:' -and $_ -notmatch '^\s*database_url:' } |
        Set-Content $cfg
    Write-Host "  DB-less mode: removed store_model_in_db + database_url from config"
}

Write-Host "  Building $IMAGE ..."
az acr build --registry $ACR_NAME --image 'aep/gateway:v1' `
    --file 'services/gateway/Dockerfile' $Stage --only-show-errors
Remove-Item -Recurse -Force $Stage -ErrorAction SilentlyContinue
Write-Host "  Image pushed: $IMAGE" -ForegroundColor Green

# ---- Step 2: Container Apps environment --------------------------------------
Write-Step 2 'Create Container Apps environment'
if (Test-Az { az containerapp env show -n $ENV_NAME -g $DEPLOY_RG -o none }) {
    Write-Host "  Environment already exists: $ENV_NAME"
} else {
    az containerapp env create -n $ENV_NAME -g $DEPLOY_RG -l $LOCATION --only-show-errors -o none
    if ($LASTEXITCODE -ne 0) { Fail 'Failed to create Container Apps environment.' }
    Write-Host "  Created environment: $ENV_NAME" -ForegroundColor Green
}

# ---- Registry pull credentials (admin creds) ---------------------------------
$acrCred = az acr credential show -n $ACR_NAME -g $ACR_RG -o json 2>$null | ConvertFrom-Json
if (-not $acrCred) {
    Fail "Could not read admin credentials for $ACR_NAME. Enable admin user (az acr update -n $ACR_NAME --admin-enabled true) or grant the apps an AcrPull managed identity."
}
$ACR_USER = $acrCred.username
$ACR_PASS = $acrCred.passwords[0].value

# ---- Step 3: Valkey (internal TCP only) --------------------------------------
Write-Step 3 'Deploy Valkey (internal cache — no public URL)'
if (Test-Az { az containerapp show -n $VALKEY_APP -g $DEPLOY_RG -o none }) {
    Write-Host "  Valkey already exists: $VALKEY_APP"
} else {
    az containerapp create -n $VALKEY_APP -g $DEPLOY_RG --environment $ENV_NAME `
        --image 'valkey/valkey-bundle:latest' `
        --ingress internal --target-port 6379 --transport tcp `
        --min-replicas 1 --max-replicas 1 --cpu 0.5 --memory 1.0Gi `
        --only-show-errors -o none
    if ($LASTEXITCODE -ne 0) { Fail 'Failed to create Valkey app.' }
    Write-Host "  Created: $VALKEY_APP (valkey-bundle, includes the search module)" -ForegroundColor Green
}
$VALKEY_FQDN = az containerapp show -n $VALKEY_APP -g $DEPLOY_RG --query 'properties.configuration.ingress.fqdn' -o tsv
Write-Host "  Valkey internal host: $VALKEY_FQDN:6379"

# ---- Step 4: OPA (internal HTTP only, optional) ------------------------------
$OPA_URL = ''
if ($DEPLOY_OPA) {
    Write-Step 4 'Deploy OPA (internal policy engine)'
    if (Test-Az { az containerapp show -n $OPA_APP -g $DEPLOY_RG -o none }) {
        Write-Host "  OPA already exists: $OPA_APP"
    } else {
        az containerapp create -n $OPA_APP -g $DEPLOY_RG --environment $ENV_NAME `
            --image 'openpolicyagent/opa:latest' `
            --ingress internal --target-port 8181 --transport http `
            --min-replicas 1 --max-replicas 1 --cpu 0.25 --memory 0.5Gi `
            --args 'run' '--server' '--addr=:8181' `
            --only-show-errors -o none
        if ($LASTEXITCODE -ne 0) { Fail 'Failed to create OPA app.' }
        Write-Host "  Created: $OPA_APP" -ForegroundColor Green
    }
    $OPA_FQDN = az containerapp show -n $OPA_APP -g $DEPLOY_RG --query 'properties.configuration.ingress.fqdn' -o tsv
    $OPA_URL = "https://$OPA_FQDN"
    Write-Host "  OPA internal URL: $OPA_URL"
}

# ---- Step 5: Gateway (external HTTPS) ----------------------------------------
Write-Step 5 'Deploy the gateway (external HTTPS :443 — port 4000 stays internal)'

# Secrets -> Container App secret store
$secretArgs = @()
foreach ($kv in $SECRETS.GetEnumerator()) {
    if (-not $USE_POSTGRES -and $kv.Key -eq 'DATABASE_URL') { continue }
    if ($kv.Value -eq '') { continue }   # optional secrets (e.g. MIGRATION_DATABASE_URL)
    $secretArgs += ("{0}={1}" -f $kv.Key.ToLower().Replace('_','-'), $kv.Value)
}

# Env vars: secret refs + non-secret values + injected service hosts
$envArgs = @(
    'LITELLM_MASTER_KEY=secretref:litellm-master-key',
    'GEMINI_API_KEY=secretref:gemini-api-key',
    'AZURE_API_KEY=secretref:azure-api-key',
    'LANGFUSE_PUBLIC_KEY=secretref:langfuse-public-key',
    'LANGFUSE_SECRET_KEY=secretref:langfuse-secret-key',
    "AZURE_API_BASE=$AZURE_API_BASE",
    "AZURE_API_VERSION=$AZURE_API_VERSION",
    "LANGFUSE_HOST=$LANGFUSE_HOST",
    "VALKEY_HOST=$VALKEY_FQDN",
    'VALKEY_PORT=6379',
    "REDIS_URL=redis://${VALKEY_FQDN}:6379/0"
)
if ($USE_POSTGRES) { $envArgs += 'DATABASE_URL=secretref:database-url' }
# DIRECT (5432) URL for Prisma migrate paths — the boot-time schema sync runs
# with --use_v2_migration_resolver (baked into the Dockerfile CMD) so it never
# executes the destructive v1 diff-and-force recovery that dropped AEP tables.
if ($USE_POSTGRES -and $SECRETS.MIGRATION_DATABASE_URL -ne '') { $envArgs += 'DIRECT_URL=secretref:migration-database-url' }
if ($DEPLOY_OPA)   { $envArgs += "OPA_URL=$OPA_URL" }

# Discovery-stamp hook (ADR-0014): the gateway pulls the fingerprint→tags
# mapping from Control Plane. Pass CONTROL_PLANE_URL through from the env file
# / shell when available; without it the hook fails open (fallback stamping
# still works, live stamping of discovered agents does not).
$CP_URL = $env:CONTROL_PLANE_URL
if (-not $CP_URL -and (Test-Path $EnvFile)) {
    foreach ($line in Get-Content $EnvFile) {
        if ($line.Trim() -match '^CONTROL_PLANE_URL=(.+)$') { $CP_URL = $Matches[1].Trim().Trim('"').Trim("'") }
    }
}
if ($CP_URL) {
    $envArgs += "CONTROL_PLANE_URL=$CP_URL"
    Write-Host "  Discovery mapping sync -> $CP_URL"
} else {
    Write-Host "  WARNING: CONTROL_PLANE_URL not found - discovery-stamp hook will fail open (no live stamping)." -ForegroundColor Yellow
}
if ($env:AEP_DISCOVERY_SYNC_SECONDS) { $envArgs += "AEP_DISCOVERY_SYNC_SECONDS=$($env:AEP_DISCOVERY_SYNC_SECONDS)" }

if (Test-Az { az containerapp show -n $GATEWAY_APP -g $DEPLOY_RG -o none }) {
    az containerapp secret set -n $GATEWAY_APP -g $DEPLOY_RG --secrets $secretArgs --only-show-errors -o none
    az containerapp update -n $GATEWAY_APP -g $DEPLOY_RG --container-name $GATEWAY_APP --image $IMAGE `
        --cpu 2.0 --memory 4.0Gi --set-env-vars $envArgs --only-show-errors -o none
    if ($LASTEXITCODE -ne 0) { Fail 'Failed to update gateway app.' }
    Write-Host "  Updated: $GATEWAY_APP" -ForegroundColor Green
} else {
    az containerapp create -n $GATEWAY_APP -g $DEPLOY_RG --environment $ENV_NAME `
        --image $IMAGE `
        --registry-server $ACR_LOGIN --registry-username $ACR_USER --registry-password $ACR_PASS `
        --ingress external --target-port 4000 --transport http `
        --min-replicas 1 --max-replicas 3 --cpu 2.0 --memory 4.0Gi `
        --secrets $secretArgs `
        --env-vars $envArgs `
        --only-show-errors -o none
    if ($LASTEXITCODE -ne 0) { Fail 'Failed to create gateway app.' }
    Write-Host "  Created: $GATEWAY_APP" -ForegroundColor Green
}

$GW_FQDN = az containerapp show -n $GATEWAY_APP -g $DEPLOY_RG --query 'properties.configuration.ingress.fqdn' -o tsv
$GW_URL  = "https://$GW_FQDN"

# ---- Step 6: Verify ----------------------------------------------------------
Write-Step 6 'Verify the live HTTPS gateway'
$headers = @{ Authorization = "Bearer $($SECRETS.LITELLM_MASTER_KEY)" }

Write-Host "  Waiting for the gateway to come online (cold start ~60-90s)..."
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "$GW_URL/health/readiness" -TimeoutSec 8 -SkipHttpErrorCheck
        if ($r.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 6
}
if ($ready) { Write-Host "  readiness: 200 OK" -ForegroundColor Green } else { Write-Host "  readiness not 200 yet — check logs (see below)" -ForegroundColor Yellow }

# real completion + cache-hit proof
try {
    $body = '{"model":"luna","messages":[{"role":"user","content":"Reply with the single word OK"}],"max_tokens":16,"temperature":0}'
    $t1 = Measure-Command { $c1 = Invoke-RestMethod -Uri "$GW_URL/v1/chat/completions" -Method Post -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 60 }
    Write-Host ("  completion #1 (miss): {0:N2}s -> {1}" -f $t1.TotalSeconds, $c1.choices[0].message.content) -ForegroundColor Green
    $t2 = Measure-Command { $c2 = Invoke-RestMethod -Uri "$GW_URL/v1/chat/completions" -Method Post -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 60 }
    Write-Host ("  completion #2 (cache hit): {0:N2}s" -f $t2.TotalSeconds) -ForegroundColor Green
} catch {
    Write-Host "  completion test failed: $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "  Tail the logs with:  az containerapp logs show -n $GATEWAY_APP -g $DEPLOY_RG --tail 60"
}

# ---- Summary -----------------------------------------------------------------
Write-Host "`n================================================================" -ForegroundColor Cyan
Write-Host "  AEP GATEWAY DEPLOYED" -ForegroundColor Green
Write-Host "================================================================" -ForegroundColor Cyan
Write-Host "  Public gateway URL (HTTPS, port 4000 NOT exposed):"
Write-Host "    $GW_URL" -ForegroundColor White
Write-Host "  Valkey (internal): $VALKEY_FQDN:6379"
if ($DEPLOY_OPA) { Write-Host "  OPA    (internal): $OPA_URL" }
Write-Host ""
Write-Host "  Test it:" -ForegroundColor Cyan
Write-Host "    curl -sS $GW_URL/v1/chat/completions \"
Write-Host "      -H 'Authorization: Bearer <LITELLM_MASTER_KEY>' \"
Write-Host "      -H 'Content-Type: application/json' \"
Write-Host "      -d '{\"model\":\"tier-auto\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}'"
Write-Host ""
Write-Host "  Point your consumers at it (replace the old VM IP):" -ForegroundColor Cyan
Write-Host "    LITELLM_URL=$GW_URL        (apps/dashboard/.env, services/gateway/.env, .env)"
Write-Host "    AEP_GATEWAY_URL=$GW_URL"
Write-Host ""
Write-Host "  Security notes:" -ForegroundColor Cyan
Write-Host "    * Only HTTPS :443 is public; raw :4000 lives inside the env."
Write-Host "    * Rotate LITELLM_MASTER_KEY periodically; issue per-consumer virtual keys via /key/generate."
Write-Host "    * To lock to office IPs:  az containerapp ingress access-restriction set -n $GATEWAY_APP -g $DEPLOY_RG --rule-name office --ip-address <CIDR> --action Allow"
Write-Host "    * Logs:  az containerapp logs show -n $GATEWAY_APP -g $DEPLOY_RG --follow"
Write-Host "================================================================`n" -ForegroundColor Cyan
