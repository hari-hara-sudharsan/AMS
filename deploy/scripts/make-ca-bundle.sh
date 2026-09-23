#!/usr/bin/env bash
# Build a combined CA bundle for the LiteLLM gateway on macOS.
#
# Why: behind a TLS-inspecting proxy (e.g. Zscaler), provider endpoints present a
# certificate signed by a corporate root CA. The macOS keychain trusts it, but
# Python's certifi bundle does not -> SSL: CERTIFICATE_VERIFY_FAILED.
#
# This concatenates certifi's bundle with the CAs in the macOS keychains so that
# Python (httpx/aiohttp) can verify both public and corporate certificates.
#
# Output: services/gateway/.certs/ca-bundle.pem  (gitignored)
# Point SSL_CERT_FILE and REQUESTS_CA_BUNDLE at this file in services/gateway/.env
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
GATEWAY_DIR="$REPO_ROOT/services/gateway"
OUT_DIR="$GATEWAY_DIR/.certs"
OUT="$OUT_DIR/ca-bundle.pem"

mkdir -p "$OUT_DIR"

CERTIFI="$(cd "$GATEWAY_DIR" && uv run python -c "import certifi; print(certifi.where())")"

{
  cat "$CERTIFI"
  security find-certificate -a -p /Library/Keychains/System.keychain 2>/dev/null || true
  security find-certificate -a -p /System/Library/Keychains/SystemRootCertificates.keychain 2>/dev/null || true
} > "$OUT"

echo "Wrote combined CA bundle: $OUT ($(wc -c < "$OUT" | tr -d ' ') bytes)"
echo "Ensure services/gateway/.env contains:"
echo "  SSL_CERT_FILE=$OUT"
echo "  REQUESTS_CA_BUNDLE=$OUT"
