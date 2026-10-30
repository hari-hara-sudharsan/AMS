# Agent Economics Platform — start the Next.js dashboard (UI).
# Backend services can stay on Docker: docker compose up -d postgres control-plane economics action-item-engine compressor opa valkey
#
# Open: http://localhost:3002/login
# NOT http://localhost:8001 — that is the Economics JSON API, not the dashboard.

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot ".." "apps" "dashboard")
$env:PORT = "3002"
Write-Host "Agent Economics dashboard -> http://localhost:3002/login"
Write-Host "Login: admin@example.com / ams-demo-2026"
pnpm dev
