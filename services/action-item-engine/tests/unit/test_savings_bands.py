"""WS2 magnitude tests: the newly savings-emitting rules produce sane bands when
cost data is present. These complement the trigger tests in test_rules.py (which
run without cost and therefore see zero bands)."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest


def _band_ok(band: dict) -> bool:
    return band["low"] <= band["mid"] <= band["high"] and band["mid"] > 0


@pytest.mark.asyncio
async def test_enable_cache_band_from_duplicate_cost():
    """enable_cache band = duplicate-call spend annualized × expected hit-rate."""
    from rules.enable_cache import evaluate_enable_cache

    def make_trace():
        t = MagicMock()
        t.metadata = {"cache_hit": False}
        t.tags = ["ae.project:proj-1", "ae.feature:chat"]
        t.input = "what is the refund policy?"  # identical → 100% repeat
        t.total_cost = 0.01
        return t

    mock_result = MagicMock()
    mock_result.data = [make_trace() for _ in range(10)]
    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)

    result = await evaluate_enable_cache(
        project_id=uuid.uuid4(), feature="chat", window_hours=24, langfuse=langfuse,
        intent_threshold=0.3, cache_hit_threshold=0.1,
    )
    assert len(result) == 1
    band = result[0].payload["savings_band"]
    assert _band_ok(band)
    assert result[0].est_savings_usd_yr == band["mid"]
    # total window cost 0.1 × dup_rate 1.0 → annualized 36.5 → mid ×0.7.
    assert band["mid"] == pytest.approx(round(36.5 * 0.7, 2), abs=0.05)


@pytest.mark.asyncio
async def test_batch_candidate_band_from_eligible_cost():
    """batch_candidate band = eligible usecase spend annualized × 0.5 discount."""
    from rules.batch_candidate import evaluate_batch_candidate

    def make_trace():
        t = MagicMock()
        t.tags = ["ae.project:proj-1", "ae.feature:reports", "ae.usecase:nightly_report"]
        t.total_cost = 0.02
        return t

    mock_result = MagicMock()
    mock_result.data = [make_trace() for _ in range(5)]
    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(), feature="reports", window_hours=24, langfuse=langfuse,
    )
    assert len(result) == 1
    band = result[0].payload["savings_band"]
    assert _band_ok(band)
    assert result[0].est_savings_usd_yr == band["mid"]
    # 5 × 0.02 = 0.1 window → annualized 36.5 → mid ×0.5.
    assert band["mid"] == pytest.approx(round(36.5 * 0.5, 2), abs=0.05)


@pytest.mark.asyncio
async def test_cache_drift_band_from_recovered_cost():
    """cache_drift band = (baseline − current hit-rate) × calls × avg_cost annualized."""
    from rules.cache_drift import evaluate_cache_drift

    hit_ids = [str(uuid.uuid4()) for _ in range(5)]
    miss_ids = [str(uuid.uuid4()) for _ in range(5)]

    def make_trace(tid, cache_hit):
        t = MagicMock()
        t.id = tid
        t.metadata = {"cache_hit": True} if cache_hit else {}
        t.total_cost = 0.03
        return t

    def make_score(tid, value):
        s = MagicMock()
        s.trace_id = tid
        s.value = value
        return s

    traces = [make_trace(t, True) for t in hit_ids] + [make_trace(t, False) for t in miss_ids]
    trace_result = MagicMock()
    trace_result.data = traces
    scores = [make_score(t, 0.6) for t in hit_ids] + [make_score(t, 0.9) for t in miss_ids]
    score_result = MagicMock()
    score_result.data = scores

    langfuse = MagicMock()
    langfuse.trace.list = AsyncMock(return_value=trace_result)
    langfuse.scores.get_many = AsyncMock(return_value=score_result)

    result = await evaluate_cache_drift(
        project_id=uuid.uuid4(), feature="search", window_hours=24, langfuse=langfuse,
        drift_threshold=0.15,
    )
    assert len(result) == 1
    band = result[0].payload["savings_band"]
    assert _band_ok(band)
    assert result[0].est_savings_usd_yr == band["mid"]
    # (0.85 − 0.5) × 10 calls × 0.03 = 0.105 window → annualized 38.325 → mid ×1.0.
    assert band["mid"] == pytest.approx(round(0.105 * 365, 2), abs=0.1)
