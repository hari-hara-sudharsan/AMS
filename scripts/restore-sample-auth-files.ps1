# Restore clean sample-auth files after a bad merge (removes <<<<<<< conflict markers).
#
# From repo root:
#   powershell -ExecutionPolicy Bypass -File scripts\restore-sample-auth-files.ps1
#
# If pull is blocked by "unmerged files", run WITH hard reset (discards ALL local changes):
#   powershell -ExecutionPolicy Bypass -File scripts\restore-sample-auth-files.ps1 -HardReset

param(
  [switch]$HardReset
)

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

$mergeHead = Join-Path ".git" "MERGE_HEAD"
$rebaseMerge = Join-Path ".git" "rebase-merge"
if ((Test-Path $mergeHead) -or (Test-Path $rebaseMerge) -or $HardReset) {
  Write-Host "Aborting in-progress merge/rebase (if any) ..."
  git merge --abort 2>$null
  git rebase --abort 2>$null
}

Write-Host "Fetching $Branch ..."
git fetch origin cursor/local-auth-fix-9f46

if ($HardReset) {
  Write-Host "Hard reset to $Branch (all local uncommitted changes will be lost) ..."
  git reset --hard $Branch
} else {
  foreach ($path in $Files) {
    Write-Host "Restoring $path"
    git checkout $Branch -- $path
  }
  Write-Host ""
  Write-Host "If 'git pull' still fails, re-run with -HardReset:"
  Write-Host "  powershell -ExecutionPolicy Bypass -File scripts\restore-sample-auth-files.ps1 -HardReset"
}

Write-Host ""
Write-Host "Verify:  git grep \"^<<<<<<< \" apps/dashboard"
Write-Host "Then:    cd apps\dashboard; pnpm dev"
Write-Host "Login:   admin@example.com / ams-demo-2026  (AMS_SAMPLE_WORKSPACE=true in .env.local)"
