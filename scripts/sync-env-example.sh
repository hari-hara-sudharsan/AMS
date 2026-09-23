#!/usr/bin/env bash
# sync-env-example.sh — verify env.docker.example covers every ${VAR} in docker-compose.yml
#
# Fails (exit 1) if compose references a var not present in env.docker.example.
# Prints a diff: missing vars (must be added) and extra vars (informational).
#
# Usage:
#   bash scripts/sync-env-example.sh            # check only
#   bash scripts/sync-env-example.sh --strict   # exit 1 on any drift
#
# The curated var→service map in env.docker.example is the source of truth
# for descriptions; this script only verifies completeness.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE="$ROOT/docker-compose.yml"
EXAMPLE="$ROOT/env.docker.example"

if [[ ! -f "$COMPOSE" ]]; then
  echo "ERROR: $COMPOSE not found" >&2
  exit 2
fi

if [[ ! -f "$EXAMPLE" ]]; then
  echo "ERROR: $EXAMPLE not found" >&2
  exit 2
fi

# Extract ${VAR} or $VAR refs from compose. Sort unique.
compose_vars=$(grep -oE '\$\{?[A-Z_][A-Z0-9_]+\}?' "$COMPOSE" | tr -d '${}' | sort -u)

# Extract KEY= lines from env.docker.example. Skip blank lines and section comments.
example_vars=$(grep -E '^[A-Z_][A-Z0-9_]+=' "$EXAMPLE" | cut -d= -f1 | sort -u)

# Diff: vars in compose but not in example (drift — must fix).
missing=()
while IFS= read -r v; do
  [[ -z "$v" ]] && continue
  if ! grep -qx "$v" <<< "$example_vars"; then
    missing+=("$v")
  fi
done <<< "$compose_vars"

# Diff: vars in example but not in compose (informational — could be doc-only or stale).
extra=()
while IFS= read -r v; do
  [[ -z "$v" ]] && continue
  if ! grep -qx "$v" <<< "$compose_vars"; then
    extra+=("$v")
  fi
done <<< "$example_vars"

echo "compose refs (\${VAR}): $(echo "$compose_vars" | wc -l | tr -d ' ')"
echo "env.docker.example vars: $(echo "$example_vars" | wc -l | tr -d ' ')"
echo ""

if [[ ${#missing[@]} -gt 0 ]]; then
  echo "MISSING (compose refs these but env.docker.example has no entry):"
  printf '  %s\n' "${missing[@]}"
fi

if [[ ${#extra[@]} -gt 0 ]]; then
  echo "EXTRA in env.docker.example (not referenced by compose — usually intentional, e.g. OPA_URL):"
  printf '  %s\n' "${extra[@]}"
fi

if [[ ${#missing[@]} -eq 0 ]]; then
  echo "OK — env.docker.example is in sync with docker-compose.yml"
  exit 0
fi

if [[ "${1:-}" == "--strict" ]]; then
  echo ""
  echo "STRICT MODE: exiting 1" >&2
  exit 1
fi

echo ""
echo "Drift detected. Add the missing vars to env.docker.example (with description) and re-run."
exit 1
