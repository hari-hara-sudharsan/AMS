# bootstrap_local.ps1 — LOCAL DEV ONLY: wait for Postgres + migrations, seed app_user.
#
# Idempotent: safe to run multiple times.
#
# Usage (from repo root, after docker compose up):
#   $env:AMS_LOCAL_DEV_PASSWORD = 'choose-a-local-password'
#   .\scripts\bootstrap_local.ps1
#
# Optional: $env:AMS_LOCAL_DEV_EMAIL = 'admin@example.com'

$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$EnvFile = if ($env:COMPOSE_ENV_FILE) { $env:COMPOSE_ENV_FILE } else { '.env' }
$SeedSql = Join-Path $Root 'scripts\seed_local_auth_user.sql'
$Email = if ($env:AMS_LOCAL_DEV_EMAIL) { $env:AMS_LOCAL_DEV_EMAIL } else { 'admin@example.com' }

function Log($msg) { Write-Host "[bootstrap] $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[bootstrap] $msg" -ForegroundColor Yellow }
function Fail($msg) { Write-Host "[bootstrap] $msg" -ForegroundColor Red; exit 2 }

if (-not (Test-Path $EnvFile)) {
  Fail "missing $EnvFile — copy env.docker.example to .env and set POSTGRES_PASSWORD"
}

if (-not $env:AMS_LOCAL_DEV_PASSWORD) {
  Fail @(
    'AMS_LOCAL_DEV_PASSWORD is not set.',
    "Example: `$env:AMS_LOCAL_DEV_PASSWORD = 'your-local-only-password'",
    'Then re-run: .\scripts\bootstrap_local.ps1'
  ) -join "`n"
}

if (-not (Select-String -Path $EnvFile -Pattern '^POSTGRES_PASSWORD=.+' -Quiet)) {
  Fail "POSTGRES_PASSWORD must be set in $EnvFile"
}

$pgUser = (docker compose exec -T postgres printenv POSTGRES_USER).Trim()
$pgDb = (docker compose exec -T postgres printenv POSTGRES_DB).Trim()

try {
  docker info | Out-Null
} catch {
  Fail 'docker daemon not reachable (is Docker Desktop running?)'
}

Log 'waiting for PostgreSQL (service: postgres)'
$deadline = (Get-Date).AddMinutes(2)
while ((Get-Date) -lt $deadline) {
  docker compose exec -T postgres pg_isready -U $pgUser -d $pgDb 2>$null | Out-Null
  if ($LASTEXITCODE -eq 0) { break }
  Start-Sleep -Seconds 2
}
if ((Get-Date) -ge $deadline) { Fail 'timeout waiting for postgres' }

Log 'waiting for control-plane migrations (alembic_version)'
$deadline = (Get-Date).AddMinutes(5)
$migrationsReady = $false
while ((Get-Date) -lt $deadline) {
  $out = docker compose exec -T postgres psql -U $pgUser -d $pgDb -tAc `
    "SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name='alembic_version' LIMIT 1"
  if ($out -match '1') { $migrationsReady = $true; break }
  Start-Sleep -Seconds 3
}
if (-not $migrationsReady) {
  Fail 'timeout waiting for alembic_version — is control-plane healthy?'
}

Log "seeding local dashboard login for $Email (table: app_user)"
Get-Content $SeedSql -Raw | docker compose exec -T postgres psql -U $pgUser -d $pgDb `
  -v "email=$Email" -v "password=$env:AMS_LOCAL_DEV_PASSWORD" -f -

Log 'optional smoke checks'
try {
  Invoke-WebRequest -Uri 'http://127.0.0.1:8003/health' -UseBasicParsing -TimeoutSec 5 | Out-Null
  Log 'control-plane /health OK'
} catch {
  Warn 'control-plane /health not reachable yet'
}

try {
  Invoke-WebRequest -Uri 'http://127.0.0.1:3000/login' -UseBasicParsing -TimeoutSec 5 | Out-Null
  Log 'dashboard /login OK — open http://127.0.0.1:3000/login'
} catch {
  Warn 'dashboard /login not reachable on host port 3000'
}

Log "done. Sign in with email=$Email and the password you set in AMS_LOCAL_DEV_PASSWORD"
