# Restore clean sample-auth files after a bad merge (removes <<<<<<< conflict markers).
# Run from repo root:  powershell -ExecutionPolicy Bypass -File scripts/restore-sample-auth-files.ps1

$ErrorActionPreference = "Stop"
$Branch = "origin/cursor/local-auth-fix-9f46"

$Files = @(
  "apps/dashboard/app/api/auth/login/route.ts",
  "apps/dashboard/app/login/page.tsx",
  "apps/dashboard/middleware.ts",
  "apps/dashboard/lib/auth/sampleUser.ts",
  "apps/dashboard/lib/auth/session.ts",
  "apps/dashboard/lib/auth/loginNextPath.ts",
  "apps/dashboard/lib/auth/parseLoginRequest.ts",
  "apps/dashboard/__tests__/auth-sample-login.test.ts",
  "apps/dashboard/__tests__/auth-login-flow.test.ts",
  "apps/dashboard/__tests__/session-token.test.ts",
  "apps/dashboard/__tests__/login-next-path.test.ts",
  "apps/dashboard/__tests__/sample-user-passwords.test.ts",
  "apps/dashboard/__tests__/no-merge-conflict-markers.test.ts"
)

Set-Location (Split-Path $PSScriptRoot -Parent)
Write-Host "Fetching $Branch ..."
git fetch origin cursor/local-auth-fix-9f46

foreach ($path in $Files) {
  Write-Host "Restoring $path"
  git checkout $Branch -- $path
}

Write-Host ""
Write-Host "Done. Restart:  cd apps/dashboard; pnpm dev"
Write-Host "Login: admin@example.com  password: ams-demo-2026  (requires AMS_SAMPLE_WORKSPACE=true in .env.local)"
