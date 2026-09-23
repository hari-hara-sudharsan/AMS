"""Tests for concurrency semaphore cap and Postgres-backed cache behaviour.

Test A: semaphore caps the number of in-flight Langfuse calls observed
         concurrently to at most the permit count.
Test B: derive_window() snaps time spans to the correct bucket labels.
Test C: serve-stale decision logic — fresh hit, stale hit, cold miss.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import cache
import fetchers
from cache import CACHE_TTL_SECONDS, derive_window


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_FROM = "2024-01-01T00:00:00Z"
_TO = "2024-01-08T00:00:00Z"   # 7-day window

_FROM_DT = datetime(2024, 1, 1, tzinfo=timezone.utc)
_TO_DT = datetime(2024, 1, 8, tzinfo=timezone.utc)


def _make_trace_page(total_pages: int = 1):
    """Return a fake Langfuse page with a single trace and cost=0.01."""
    mock_trace = MagicMock()
    mock_trace.id = "t1"
    mock_trace.total_cost = 0.01
    meta = MagicMock()
    meta.total_pages = total_pages
    return MagicMock(data=[mock_trace], meta=meta)


# ---------------------------------------------------------------------------
# Test A — semaphore caps observed in-flight concurrency
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_semaphore_caps_concurrency():
    """At most `permit_count` fetch_traces coroutines may be inside the Langfuse
    call simultaneously, regardless of how many are launched concurrently."""
    permit_count = 2
    original_semaphore = fetchers._langfuse_semaphore

    fetchers._langfuse_semaphore = asyncio.Semaphore(permit_count)

    in_flight = 0
    max_seen = 0

    async def fake_trace_list(**kwargs):
        nonlocal in_flight, max_seen
        in_flight += 1
        max_seen = max(max_seen, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return MagicMock(
            data=[MagicMock(id="t", total_cost=0.0)],
            meta=MagicMock(total_pages=1),
        )

    client = AsyncMock()
    client.trace = AsyncMock()
    client.trace.list = fake_trace_list

    try:
        await asyncio.gather(
            *[
                fetchers.fetch_traces(client, f"p{i}", None, _FROM_DT, _TO_DT)
                for i in range(10)
            ]
        )
    finally:
        fetchers._langfuse_semaphore = original_semaphore

    assert max_seen <= permit_count, (
        f"Expected max in-flight <= {permit_count}, got {max_seen}"
    )


# ---------------------------------------------------------------------------
# Test B — derive_window() snapping logic
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("hours,expected", [
    (1, "24h"),        # 1 h → 24h bucket
    (23, "24h"),       # 23 h → 24h bucket
    (24, "24h"),       # exactly 24 h → 24h bucket
    (36, "24h"),       # 36 h ≤ 1.5×24h upper bound → "24h"
    (48, "7d"),        # 48 h > 1.5×24h, ≤ 1.5×7d → "7d"
    (7 * 24, "7d"),    # exactly 7 days → "7d"
    (10 * 24, "7d"),   # 10 days still ≤ 1.5×7d (10.5d) → "7d"
    (11 * 24, "30d"),  # 11 days > 1.5×7d → "30d"
    (30 * 24, "30d"),  # 30 days ≤ 1.5×30d (45d) → "30d"
    (90 * 24, "90d"),  # 90 days > 1.5×30d → "90d"
])
def test_derive_window(hours, expected):
    """derive_window() snaps span to nearest named bucket."""
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    from_dt = base
    to_dt = base + timedelta(hours=hours)
    result = derive_window(from_dt, to_dt)
    assert result == expected, (
        f"Expected derive_window for {hours}h span = '{expected}', got '{result}'"
    )


# ---------------------------------------------------------------------------
# Test C — serve-stale decision logic (mocked get_cached / upsert_cache)
# ---------------------------------------------------------------------------

def _make_cached_response_payload() -> dict:
    """A minimal CostPerTaskResponse payload dict."""
    return {
        "project": "p",
        "feature": "all",
        "window_from": _FROM,
        "window_to": _TO,
        "cost_per_task_usd": 0.05,
        "total_cost_usd": 0.50,
        "task_count": 10,
        "truncated": False,
    }


@pytest.mark.asyncio
async def test_fresh_cache_hit_skips_langfuse(test_client, mock_langfuse):
    """A fresh cached row (age < TTL) must be returned without calling Langfuse."""
    payload = _make_cached_response_payload()
    age_fresh = 60.0  # 60 seconds — well under 24h TTL

    with patch("domains.cost.router.get_cached", new=AsyncMock(return_value=(payload, age_fresh))):
        resp = test_client.get(f"/metrics/cost-per-task?project=p&from={_FROM}&to={_TO}")

    assert resp.status_code == 200
    assert resp.json()["cost_per_task_usd"] == 0.05
    # Langfuse must NOT have been called.
    assert mock_langfuse.trace.list.call_count == 0


@pytest.mark.asyncio
async def test_cold_miss_calls_langfuse_and_upserts(test_client, mock_langfuse):
    """A cold miss (no cache row) must compute from Langfuse and upsert the result."""
    mock_langfuse.trace.list.return_value = _make_trace_page(total_pages=1)

    upsert_mock = AsyncMock()
    with (
        patch("domains.cost.router.get_cached", new=AsyncMock(return_value=(None, None))),
        patch("domains.cost.router.upsert_cache", new=upsert_mock),
    ):
        resp = test_client.get(f"/metrics/cost-per-task?project=p&from={_FROM}&to={_TO}")

    assert resp.status_code == 200
    # Langfuse was called for the live fetch.
    assert mock_langfuse.trace.list.call_count >= 1
    # Cache was populated.
    assert upsert_mock.call_count == 1


@pytest.mark.asyncio
async def test_stale_cache_returns_immediately(test_client, mock_langfuse):
    """A stale row (age >= TTL) must be returned immediately (not recomputed inline)."""
    payload = _make_cached_response_payload()
    age_stale = float(CACHE_TTL_SECONDS + 1)

    with patch("domains.cost.router.get_cached", new=AsyncMock(return_value=(payload, age_stale))):
        resp = test_client.get(f"/metrics/cost-per-task?project=p&from={_FROM}&to={_TO}")

    assert resp.status_code == 200
    # The stale payload is returned immediately (Langfuse not called inline).
    assert resp.json()["cost_per_task_usd"] == 0.05
    # Langfuse is NOT called synchronously on stale hit.
    assert mock_langfuse.trace.list.call_count == 0


# ---------------------------------------------------------------------------
# Test D — different window snaps to same bucket → same cache key
# ---------------------------------------------------------------------------

def test_derive_window_dashboard_jitter():
    """Two requests differing by seconds should snap to the same 7d bucket."""
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    to1 = base + timedelta(days=7, seconds=0)
    to2 = base + timedelta(days=7, seconds=30)  # 30s jitter from new Date()

    assert derive_window(base, to1) == derive_window(base, to2), (
        "30-second jitter in 7d window must not produce a different bucket"
    )
