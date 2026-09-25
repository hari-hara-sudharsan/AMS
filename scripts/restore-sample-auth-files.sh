#!/usr/bin/env bash
# Restore clean sample-auth files after a bad merge. Run from repo root.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
BRANCH="origin/cursor/local-auth-fix-9f46"
git fetch origin cursor/local-auth-fix-9f46
FILES=(
  apps/dashboard/app/api/auth/login/route.ts
  apps/dashboard/app/login/page.tsx
  apps/dashboard/middleware.ts
  apps/dashboard/lib/auth/sampleUser.ts
  apps/dashboard/lib/auth/session.ts
  apps/dashboard/lib/auth/loginNextPath.ts
  apps/dashboard/lib/auth/parseLoginRequest.ts
  apps/dashboard/__tests__/auth-sample-login.test.ts
  apps/dashboard/__tests__/auth-login-flow.test.ts
  apps/dashboard/__tests__/session-token.test.ts
  apps/dashboard/__tests__/login-next-path.test.ts
  apps/dashboard/__tests__/sample-user-passwords.test.ts
  apps/dashboard/__tests__/no-merge-conflict-markers.test.ts
)
for f in "${FILES[@]}"; do
  echo "Restoring $f"
  git checkout "$BRANCH" -- "$f"
done
echo "Done. cd apps/dashboard && pnpm dev"
