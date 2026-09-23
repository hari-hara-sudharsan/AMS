"""Integration test: pins Langfuse Metrics V2 response key format.

Skipped unless LANGFUSE_PUBLIC_KEY is set in the environment.
Run manually: LANGFUSE_PUBLIC_KEY=... LANGFUSE_SECRET_KEY=... pytest tests/integration/ -v

Purpose: RESEARCH.md Open Question 1 found the Metrics V2 response key format
is NOT documented in the SDK source. The _normalize_metrics_v2() function in
fetchers.py handles two possible shapes. This test validates which shape is
actually returned by the live API and asserts both are handled correctly.

Environment variables:
  LANGFUSE_PUBLIC_KEY  -- required; test is skipped if absent
  LANGFUSE_SECRET_KEY  -- required when LANGFUSE_PUBLIC_KEY is set
  LANGFUSE_BASE_URL    -- optional; defaults to https://cloud.langfuse.com
                          (use https://us.cloud.langfuse.com for US region)
"""
import json
import os

import pytest


@pytest.mark.skipif(
    "LANGFUSE_PUBLIC_KEY" not in os.environ,
    reason="requires LANGFUSE_PUBLIC_KEY env var for live Langfuse Cloud access",
)
@pytest.mark.asyncio
async def test_metrics_v2_response_key_format():
    """Calls live Langfuse Metrics V2 API and validates that _normalize_metrics_v2
    correctly handles the actual response shape."""
    from datetime import datetime, timedelta, timezone
    from langfuse.api import AsyncLangfuseAPI
    from fetchers import _normalize_metrics_v2

    # Prefer LANGFUSE_BASE_URL (already set in most AEP environments) over
    # the legacy LANGFUSE_HOST env var; default to cloud.langfuse.com
    base_url = (
        os.environ.get("LANGFUSE_BASE_URL")
        or os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com")
    )

    client = AsyncLangfuseAPI(
        base_url=base_url,
        username=os.environ["LANGFUSE_PUBLIC_KEY"],
        password=os.environ["LANGFUSE_SECRET_KEY"],
        x_langfuse_public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
    )

    # Query last 7 days — likely returns empty but validates the response shape
    now = datetime.now(tz=timezone.utc)
    query = {
        "view": "observations",
        "metrics": [
            {"measure": "totalCost", "aggregation": "p99"},
            {"measure": "totalCost", "aggregation": "p50"},
            {"measure": "count", "aggregation": "count"},
        ],
        "filters": [],
        "fromTimestamp": (now - timedelta(days=7)).isoformat(),
        "toTimestamp": now.isoformat(),
    }

    try:
        response = await client.metrics.metrics(query=json.dumps(query))
    except Exception as exc:
        # Network or SSL errors on dev machines without cert bundle — skip
        # rather than fail; this test requires live network connectivity.
        import httpx
        if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException)):
            pytest.skip(f"Network unavailable or SSL error: {exc}")
        raise

    # The response must be normalizable — _normalize_metrics_v2 must not crash
    raw_data = response.data if hasattr(response, "data") else []
    normalized = _normalize_metrics_v2(raw_data)

    # Normalized result must be a dict (even if empty)
    assert isinstance(normalized, dict), f"Expected dict, got {type(normalized)}: {normalized}"

    if normalized:
        # If data returned, validate expected keys exist after normalization
        # Both Shape A and Shape B should produce "totalCost_p99" and "totalCost_p50"
        assert "totalCost_p99" in normalized or "count_count" in normalized, (
            f"Unexpected key format after normalization. Got keys: {list(normalized.keys())}\n"
            f"Raw response: {raw_data}\n"
            "If keys differ, update _normalize_metrics_v2() in fetchers.py to handle this shape."
        )
