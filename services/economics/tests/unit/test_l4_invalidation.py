"""Tests for L4 metric-cache event invalidation and threshold-aware cache keys.

Covers:
  * cache.force_stale_scores_endpoints() — issues an UPDATE that stamps
    score-dependent rows stale (serve-stale, not DELETE); degrades to 0 with
    no session maker.
  * routers.metrics.cached_metric — per-request thresholds (outcome_threshold,
    tail_ratio_threshold) discriminate the cache key so distinct thresholds do
    not collide.
  * GET /metrics/_cache-stats — read-only debug endpoint returns 200 with a
    scores_cache block.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import cache
import domains._shared as metrics


# ─── force_stale_scores_endpoints ────────────────────────────────────────────

class _FakeSession:
    """Minimal async-context-manager session that records executed SQL."""

    def __init__(self, recorder: list):
        self._recorder = recorder

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, params=None):
        self._recorder.append((sql, params))
        result = MagicMock()
        result.rowcount = 3
        return result

    async def commit(self):
        pass


async def test_force_stale_issues_update_against_cache_table():
    recorded: list = []

    def _maker():
        return _FakeSession(recorded)

    with patch("database.get_session_maker", return_value=_maker):
        n = await cache.force_stale_scores_endpoints()

    assert n == 3
    assert len(recorded) == 1
    sql, params = recorded[0]
    text = str(sql)
    assert "economics_metrics_cache" in text
    assert "computed_at" in text
    # endpoint IN-list bind is present, and bound to the score-dependent set.
    assert "IN" in text
    assert set(params["endpoints"]) == set(cache.SCORE_DEPENDENT_ENDPOINTS)


async def test_force_stale_no_session_maker_returns_zero():
    with patch("database.get_session_maker", return_value=None):
        n = await cache.force_stale_scores_endpoints()
    assert n == 0


async def test_force_stale_swallows_errors_returns_zero():
    def _boom():
        raise RuntimeError("db down")

    with patch("database.get_session_maker", return_value=_boom):
        n = await cache.force_stale_scores_endpoints()
    assert n == 0


# ─── force_stale_facts_endpoints ─────────────────────────────────────────────

async def test_force_stale_facts_issues_update_against_cache_table():
    recorded: list = []

    def _maker():
        return _FakeSession(recorded)

    with patch("database.get_session_maker", return_value=_maker):
        n = await cache.force_stale_facts_endpoints()

    assert n == 3
    assert len(recorded) == 1
    sql, params = recorded[0]
    assert "economics_metrics_cache" in str(sql)
    assert set(params["endpoints"]) == set(cache.FACTS_DEPENDENT_ENDPOINTS)
    # facts and scores endpoint sets are disjoint -- a sync bumps both without
    # double-invalidating the same row twice for no reason.
    assert set(cache.FACTS_DEPENDENT_ENDPOINTS).isdisjoint(cache.SCORE_DEPENDENT_ENDPOINTS)


async def test_force_stale_facts_no_session_maker_returns_zero():
    with patch("database.get_session_maker", return_value=None):
        n = await cache.force_stale_facts_endpoints()
    assert n == 0


# ─── cached_metric threshold-in-key ──────────────────────────────────────────

class _DummyResp:
    def __init__(self, **kw):
        self._kw = kw

    def model_dump(self, mode="json"):
        return dict(self._kw)


async def _invoke_with_threshold(recorded_keys: list, **extra_kwargs):
    """Invoke a dummy cached_metric-decorated handler and record the cache key
    (3rd positional arg = endpoint_key) passed to get_cached.
    """
    async def _fake_get_cached(project, feature, endpoint_key, window):
        recorded_keys.append(endpoint_key)
        return None, None

    @metrics.cached_metric("cost-per-outcome", _DummyResp)
    async def handler(**kwargs):
        return _DummyResp(ok=True)

    with (
        patch("domains._shared.get_cached", new=AsyncMock(side_effect=_fake_get_cached)),
        patch("domains._shared.upsert_cache", new=AsyncMock()),
    ):
        await handler(
            project="p",
            feature=None,
            from_ts="2024-01-01T00:00:00Z",
            to_ts="2024-01-02T00:00:00Z",
            **extra_kwargs,
        )


async def test_cached_metric_distinct_outcome_threshold_distinct_key():
    keys: list = []
    await _invoke_with_threshold(keys, outcome_threshold=0.7)
    await _invoke_with_threshold(keys, outcome_threshold=0.9)
    assert keys[0] != keys[1]
    assert keys[0] == "cost-per-outcome:ot=0.7"
    assert keys[1] == "cost-per-outcome:ot=0.9"


async def test_cached_metric_same_outcome_threshold_same_key():
    keys: list = []
    await _invoke_with_threshold(keys, outcome_threshold=0.7)
    await _invoke_with_threshold(keys, outcome_threshold=0.7)
    assert keys[0] == keys[1] == "cost-per-outcome:ot=0.7"


async def test_cached_metric_tail_ratio_threshold_in_key():
    keys: list = []
    await _invoke_with_threshold(keys, tail_ratio_threshold=10.0)
    await _invoke_with_threshold(keys, tail_ratio_threshold=5.0)
    assert keys[0] != keys[1]
    assert keys[0] == "cost-per-outcome:trt=10.0"
    assert keys[1] == "cost-per-outcome:trt=5.0"


async def test_cached_metric_no_threshold_base_key():
    keys: list = []
    await _invoke_with_threshold(keys)
    assert keys[0] == "cost-per-outcome"


# ─── /metrics/_cache-stats debug endpoint ────────────────────────────────────

def test_cache_stats_endpoint_returns_200(test_client):
    resp = test_client.get("/metrics/_cache-stats")
    assert resp.status_code == 200
    body = resp.json()
    assert "scores_cache" in body
    assert isinstance(body["scores_cache"], dict)
    # scores_cache disabled by default in unit tests — still a real block.
    assert "enabled" in body["scores_cache"]
    assert "l4_ttl_seconds" in body
