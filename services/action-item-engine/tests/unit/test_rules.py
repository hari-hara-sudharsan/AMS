"""Unit tests for action-item rule evaluate_*() functions.

Tests for Economics Service rules (Task 1) are fully implemented.
Tests for Langfuse-direct rules (Task 2) are also fully implemented.
The dedup test remains xfail (Plan 03 work).
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import json

import httpx
import pytest


# ---------------------------------------------------------------------------
# Task 1: Economics Service rules
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evaluate_runaway_risk_triggers_when_tail_ratio_exceeded():
    """AI-01: runaway_risk fires when tail_ratio > RUNAWAY_TAIL_RATIO_T."""
    from rules.runaway_risk import evaluate_runaway_risk

    client = AsyncMock(spec=httpx.AsyncClient)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "tail_ratio": 15.0,
        "p99_cost_usd": 0.5,
        "p50_cost_usd": 0.03,
        "p99_iterations": 5,
        "task_count": 100,
    }
    mock_resp.raise_for_status = MagicMock()
    client.get = AsyncMock(return_value=mock_resp)

    result = await evaluate_runaway_risk(
        project_id=uuid.uuid4(),
        window_hours=24,
        economics_client=client,
        langfuse=AsyncMock(),
        tail_ratio_threshold=10.0,
    )

    assert len(result) == 1
    assert result[0].kind == "runaway_risk"
    assert result[0].quality_risk == "none"
    assert result[0].payload["budget_duration"] == "1d"
    assert result[0].payload["max_budget"] == round(0.5 * 1.5, 4)
    # WS2: risk-avoidance band present; est_savings = band mid, mid > 0 here.
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]
    assert band["mid"] > 0


@pytest.mark.asyncio
async def test_evaluate_runaway_risk_no_trigger_below_threshold():
    """runaway_risk returns [] when tail_ratio=5.0 (below 10.0 threshold)."""
    from rules.runaway_risk import evaluate_runaway_risk

    client = AsyncMock(spec=httpx.AsyncClient)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "tail_ratio": 5.0,
        "p99_cost_usd": 0.1,
        "p50_cost_usd": 0.03,
        "p99_iterations": 3,
        "task_count": 50,
    }
    mock_resp.raise_for_status = MagicMock()
    client.get = AsyncMock(return_value=mock_resp)

    result = await evaluate_runaway_risk(
        project_id=uuid.uuid4(),
        window_hours=24,
        economics_client=client,
        langfuse=AsyncMock(),
        tail_ratio_threshold=10.0,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_runaway_risk_returns_empty_on_error():
    """runaway_risk returns [] when economics_client raises an exception."""
    from rules.runaway_risk import evaluate_runaway_risk

    client = AsyncMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=httpx.ConnectError("connection refused"))

    result = await evaluate_runaway_risk(
        project_id=uuid.uuid4(),
        window_hours=24,
        economics_client=client,
        langfuse=AsyncMock(),
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_prompt_compress_triggers_when_tokens_high():
    """AI-01: prompt_compress fires when system prompt tokens > threshold AND calls/day > threshold."""
    from rules.prompt_compress import evaluate_prompt_compress

    # Mock Langfuse: trace.list returns 2 scoped traces; observations returns 120 generations
    # with mean input_tokens=2000 and a large (~2000 token) system prompt.
    trace_id_1 = str(uuid.uuid4())
    trace_id_2 = str(uuid.uuid4())

    # Compressor sidecar is unreachable in unit tests → rule falls back to len//4
    # for system prompt tokens. 8000 chars ≈ 2000 tokens > 1000 threshold.
    big_system_prompt = "You are a very detailed assistant. " * 230  # ~8050 chars

    def make_obs(trace_id, input_tokens):
        o = MagicMock()
        o.trace_id = trace_id
        # langfuse 4.x: prompt token count lives in usage_details["input"]
        o.usage_details = {"input": input_tokens}
        o.provided_model_name = "gpt-5.6-sol"
        o.input = json.dumps([
            {"role": "system", "content": big_system_prompt},
            {"role": "user", "content": "hello"},
        ])
        return o

    mock_trace_result = MagicMock()
    mock_trace_result.data = [
        MagicMock(id=trace_id_1),
        MagicMock(id=trace_id_2),
    ]
    mock_obs_result = MagicMock()
    # 120 obs in 24h = 120 calls/day > 100 threshold; all with 2000 input tokens
    mock_obs_result.data = [make_obs(trace_id_1, 2000)] * 60 + [make_obs(trace_id_2, 2000)] * 60
    mock_obs_result.meta = MagicMock(cursor=None)  # single page

    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_trace_result)
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    # Economics client returns cost data for savings estimate
    econ_client = AsyncMock(spec=httpx.AsyncClient)
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"cost_per_task_usd": 0.005, "total_cost_usd": 5.0, "task_count": 120}
    mock_resp.raise_for_status = MagicMock()
    econ_client.get = AsyncMock(return_value=mock_resp)

    result = await evaluate_prompt_compress(
        project_id=uuid.uuid4(),
        feature="chat",
        window_hours=24,
        economics_client=econ_client,
        langfuse=langfuse,
        call_threshold=100,
    )

    assert len(result) == 1
    assert result[0].kind == "prompt_compress"
    assert result[0].quality_risk == "eval_required"
    assert result[0].payload["enable_compression"] is True
    assert result[0].payload["route"] == "chat"
    assert result[0].payload["mean_input_tokens"] == 2000.0
    # WS1/WS2: est_savings_usd_yr is now the band mid (point estimate), not low.
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]
    assert band["low"] <= band["mid"] <= band["high"]
    assert band["mid"] > 0


@pytest.mark.asyncio
async def test_evaluate_model_downgrade_triggers_on_frontier_spend():
    """AI-01: model_downgrade fires when frontier model share > 50% of scoped observations."""
    from rules.model_downgrade import evaluate_model_downgrade

    trace_id = str(uuid.uuid4())

    def make_obs(trace_id, model):
        o = MagicMock()
        o.trace_id = trace_id
        # langfuse 4.x: model name lives in provided_model_name
        o.provided_model_name = model
        # usage_details is a dict[str,int] | None in the Langfuse SDK; set a
        # realistic dict so the savings computation reads token counts instead
        # of a bare MagicMock (which is truthy and breaks the `or {}` guard).
        o.usage_details = {"input": 800, "output": 300}
        return o

    mock_trace_result = MagicMock()
    mock_trace_result.data = [MagicMock(id=trace_id)]
    mock_obs_result = MagicMock()
    # 80 frontier + 20 mid = 80% frontier share (> 50%); 100 obs clears min_obs=30.
    # Frontier tier is gpt-5.6-sol on the Azure-only deployment (see
    # rules.model_downgrade._FRONTIER_MODELS); gpt-5.6-luna is the mid/low tier.
    mock_obs_result.data = [make_obs(trace_id, "gpt-5.6-sol")] * 80 + [make_obs(trace_id, "gpt-5.6-luna")] * 20
    mock_obs_result.meta = MagicMock(cursor=None)  # single page

    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_trace_result)
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    # Economics client returns cost data for savings estimate
    econ_client = AsyncMock(spec=httpx.AsyncClient)
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"cost_per_task_usd": 0.15, "total_cost_usd": 15.0, "task_count": 100}
    mock_resp.raise_for_status = MagicMock()
    econ_client.get = AsyncMock(return_value=mock_resp)

    result = await evaluate_model_downgrade(
        project_id=uuid.uuid4(),
        feature="summarize",
        window_hours=24,
        economics_client=econ_client,
        langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "model_downgrade"
    assert result[0].quality_risk == "eval_required"
    assert result[0].payload["routing_update"]["from"] == "tier-high"
    # Cheapest tier below frontier (tier-high) is tier-low; the eval gate climbs
    # to a more expensive passing tier if tier-low fails quality.
    assert result[0].payload["routing_update"]["to"] == "tier-low"
    assert result[0].payload["candidate_tiers"] == ["tier-low", "tier-mid"]
    # WS1/WS2: est_savings_usd_yr is now the band mid (point estimate), not low.
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]
    assert band["low"] <= band["mid"] <= band["high"]
    assert band["mid"] > 0


# ---------------------------------------------------------------------------
# Task 2: Langfuse-direct rules
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evaluate_enable_cache_triggers_when_intent_rate_high():
    """AI-01: enable_cache fires when repeated_intent_rate > 0.3 AND cache_hit_rate < 0.1."""
    from rules.enable_cache import evaluate_enable_cache

    # Build 10 mock traces with no cache_hit and identical input content.
    # cache_hit_rate = 0/10 = 0.0 < 0.1; content_repeat_rate = 10/10 = 1.0 > 0.3.
    def make_trace(cache_hit=False, tags=None, input_text="what is the refund policy?"):
        t = MagicMock()
        t.metadata = {"cache_hit": cache_hit}
        t.tags = tags or ["ae.project:proj-1", "ae.feature:chat"]
        t.input = input_text
        return t

    traces = [make_trace(cache_hit=False) for _ in range(10)]

    mock_result = MagicMock()
    mock_result.data = traces

    langfuse = AsyncMock()
    langfuse.trace = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)

    result = await evaluate_enable_cache(
        project_id=uuid.uuid4(),
        feature="chat",
        window_hours=24,
        langfuse=langfuse,
        intent_threshold=0.3,
        cache_hit_threshold=0.1,
    )

    assert len(result) == 1
    assert result[0].kind == "enable_cache"
    assert result[0].quality_risk == "none"
    assert result[0].payload["cache_params"]["enabled"] is True
    assert result[0].payload["cache_params"]["similarity_threshold"] == 0.92
    # WS2: band present; est_savings = band mid (0 here since mock traces carry no cost).
    assert "savings_band" in result[0].payload
    assert result[0].est_savings_usd_yr == result[0].payload["savings_band"]["mid"]


@pytest.mark.asyncio
async def test_evaluate_untagged_spend_triggers_when_share_exceeded():
    """AI-01: untagged_spend fires when untagged cost share > 10%."""
    from rules.untagged_spend import evaluate_untagged_spend

    project_id = uuid.uuid4()
    ptag = f"ae.project:{project_id}"
    records = [
        # Fully-tagged record belonging to this project (NOT counted as untagged)
        {"spend": 8.0, "tags": [ptag, "ae.feature:chat", "ae.team:cx",
                                "ae.usecase:support", "ae.agent_name:bot"]},
        # Belongs to project but missing finer tags (incomplete attribution)
        {"spend": 3.0, "tags": [ptag]},
        # Belongs to project, partially tagged (still incomplete)
        {"spend": 1.0, "tags": [ptag, "ae.feature:chat"]},
        # Different project — must be excluded from this project's denominator
        {"spend": 99.0, "tags": ["ae.project:other", "ae.feature:x"]},
    ]

    litellm_client = AsyncMock(spec=httpx.AsyncClient)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = records
    mock_resp.raise_for_status = MagicMock()
    litellm_client.get = AsyncMock(return_value=mock_resp)

    result = await evaluate_untagged_spend(
        project_id=project_id,
        window_hours=24,
        langfuse=AsyncMock(),
        litellm_client=litellm_client,
        untagged_threshold=0.10,
    )

    # Project total = 12.0; incomplete = 3.0 + 1.0 = 4.0; share = 0.33 > 0.10.
    # The 99.0 record from "other" project is excluded (multi-tenancy fix).
    assert len(result) == 1
    assert result[0].kind == "untagged_spend"
    assert result[0].quality_risk == "none"
    assert result[0].payload["action"] == "investigate"
    assert result[0].payload["untagged_cost_usd"] == round(4.0, 4)


@pytest.mark.asyncio
async def test_evaluate_batch_candidate_triggers_on_async_usecase():
    """AI-01: batch_candidate fires when ae.usecase contains async signal (batch/nightly/report)."""
    from rules.batch_candidate import evaluate_batch_candidate

    def make_trace(usecase: str):
        t = MagicMock()
        t.tags = [
            "ae.project:proj-1",
            "ae.feature:reports",
            f"ae.usecase:{usecase}",
        ]
        return t

    # 5 traces clears BATCH_MIN_COUNT=5; no latency-sensitive SLA tag → not vetoed
    traces = [make_trace("nightly_report") for _ in range(5)]

    mock_result = MagicMock()
    mock_result.data = traces

    def make_obs(model: str, inp: int, out: int):
        o = MagicMock()
        o.provided_model_name = model
        o.model = model
        o.usage_details = {"input": inp, "output": out}
        return o

    obs_result = MagicMock()
    obs_result.data = [make_obs("gpt-5.6-luna", 500, 200) for _ in range(5)]
    obs_result.meta = MagicMock()
    obs_result.meta.cursor = None

    langfuse = AsyncMock()
    langfuse.trace = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)
    langfuse.observations = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=obs_result)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(),
        feature="reports",
        window_hours=24,
        langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "batch_candidate"
    assert result[0].quality_risk == "none"
    assert result[0].payload["move_to_batch_api"] is True
    # usecase value should contain "nightly" signal
    assert "nightly" in result[0].payload["usecase"].lower()
    # WS2: band present; est_savings = band mid.
    assert "savings_band" in result[0].payload
    assert result[0].est_savings_usd_yr == result[0].payload["savings_band"]["mid"]
    # New fields required by the dashboard pricing grid
    assert result[0].payload["current_model"] == "gpt-5.6-luna"
    assert result[0].payload["mean_input_tokens"] == 500.0
    assert result[0].payload["mean_output_tokens"] == 200.0


@pytest.mark.asyncio
async def test_evaluate_governance_gap_triggers_on_missing_tags():
    """WS3: governance_gap fires from llm_call_facts (Postgres) when an agent's
    calls are missing required attribution dimensions."""
    from rules.governance_gap import evaluate_governance_gap

    # One agent bucket ('support-bot') missing team (mirrors old Langfuse test).
    fake_row = {
        "agent": "support-bot",
        "missing_feature": False,
        "missing_team": True,
        "missing_agent_name": False,
        "missing_environment": False,
        "missing_usecase": False,
        "n": 42,
    }
    conn = AsyncMock()
    conn.fetch = AsyncMock(return_value=[fake_row])
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)

    result = await evaluate_governance_gap(
        project_id="proj-1",
        window_hours=24,
        langfuse=AsyncMock(),
        pool=pool,
    )

    assert len(result) == 1
    assert result[0].kind == "governance_gap"
    assert result[0].quality_risk == "none"
    assert result[0].est_savings_usd_yr == 0.0
    assert result[0].payload["block_at_gateway"] is True
    assert result[0].payload["agent"] == "support-bot"
    assert result[0].payload["missing_tags"] == ["ae.team"]


@pytest.mark.asyncio
async def test_evaluate_governance_gap_returns_empty_without_pool():
    """WS3: governance_gap is Postgres-backed — no pool means no signal (never crashes)."""
    from rules.governance_gap import evaluate_governance_gap

    result = await evaluate_governance_gap(
        project_id="proj-1", window_hours=24, langfuse=AsyncMock(), pool=None,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_governance_gap_floors_window_to_cutoff():
    """AIE hardening: when a durable ingestion cutoff is threaded in, the aggregate
    adds an extra ``start_time >= $3`` floor and passes the cutoff as a param, so
    pre-cutoff facts (e.g. wiped-then-replayed traffic) are never analyzed."""
    from datetime import datetime, timezone
    from rules.governance_gap import evaluate_governance_gap

    fake_row = {
        "agent": "support-bot",
        "missing_feature": False,
        "missing_team": True,
        "missing_agent_name": False,
        "missing_environment": False,
        "missing_usecase": False,
        "n": 42,
    }
    conn = AsyncMock()
    conn.fetch = AsyncMock(return_value=[fake_row])
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)

    cutoff = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = await evaluate_governance_gap(
        project_id="proj-1", window_hours=24, langfuse=AsyncMock(), pool=pool, cutoff=cutoff,
    )

    assert len(result) == 1
    # SQL must carry the floored start: query text gained the $3 predicate and the
    # cutoff is the third positional param.
    args, _ = conn.fetch.call_args
    query_text = args[0]
    params = args[1:]
    assert "start_time >= $3" in query_text
    assert cutoff in params
    assert params == ("proj-1", params[1], cutoff)


# ---------------------------------------------------------------------------
# Phase 6: Cache drift rule tests (OPT-01)
# ---------------------------------------------------------------------------


class TestCacheDrift:
    """Unit tests for evaluate_cache_drift (OPT-01)."""

    def _make_trace(self, trace_id: str, cache_hit: bool) -> MagicMock:
        t = MagicMock()
        t.id = trace_id
        t.metadata = {"cache_hit": True} if cache_hit else {}
        return t

    def _make_score(self, trace_id: str, value: float) -> MagicMock:
        s = MagicMock()
        s.trace_id = trace_id
        s.value = value
        return s

    def _make_langfuse(self, hit_ids, miss_ids, hit_score=0.6, miss_score=0.9):
        """Build langfuse mock with trace.list and bulk scores.get_many configured.

        cache_drift now bulk-fetches scores in one paginated pass (no per-trace
        N+1), so scores.get_many is called WITHOUT trace_id and returns all scores
        at once, each carrying its own trace_id.
        """
        langfuse = MagicMock()

        traces = (
            [self._make_trace(tid, cache_hit=True) for tid in hit_ids]
            + [self._make_trace(tid, cache_hit=False) for tid in miss_ids]
        )
        trace_list_result = MagicMock()
        trace_list_result.data = traces
        langfuse.trace.list = AsyncMock(return_value=trace_list_result)

        all_scores = (
            [self._make_score(tid, hit_score) for tid in hit_ids]
            + [self._make_score(tid, miss_score) for tid in miss_ids]
        )
        score_result = MagicMock()
        score_result.data = all_scores
        langfuse.scores.get_many = AsyncMock(return_value=score_result)
        return langfuse

    @pytest.mark.asyncio
    async def test_cache_drift_triggers_when_drift_exceeds_threshold(self):
        """OPT-01: evaluate_cache_drift fires when score_miss - score_hit > threshold."""
        from rules.cache_drift import evaluate_cache_drift

        hit_ids = [str(uuid.uuid4()) for _ in range(5)]
        miss_ids = [str(uuid.uuid4()) for _ in range(5)]
        # score_miss=0.9, score_hit=0.6 -> drift=0.3 > threshold=0.15
        langfuse = self._make_langfuse(hit_ids, miss_ids, hit_score=0.6, miss_score=0.9)

        result = await evaluate_cache_drift(
            project_id=uuid.uuid4(),
            feature="search",
            window_hours=24,
            langfuse=langfuse,
            drift_threshold=0.15,
        )

        assert len(result) == 1
        candidate = result[0]
        assert candidate.kind == "cache_drift"
        assert candidate.quality_risk == "eval_required"
        assert candidate.payload["tighten_similarity_threshold"] is True
        assert "proposed_threshold" in candidate.payload
        assert candidate.payload["route"] == "search"
        # WS2: band present; est_savings = band mid.
        assert "savings_band" in candidate.payload
        assert candidate.est_savings_usd_yr == candidate.payload["savings_band"]["mid"]

    @pytest.mark.asyncio
    async def test_cache_drift_no_trigger_below_threshold(self):
        """evaluate_cache_drift returns [] when drift is at or below threshold."""
        from rules.cache_drift import evaluate_cache_drift

        hit_ids = [str(uuid.uuid4()) for _ in range(5)]
        miss_ids = [str(uuid.uuid4()) for _ in range(5)]
        # score_miss=0.75, score_hit=0.70 -> drift=0.05 < threshold=0.15
        langfuse = self._make_langfuse(hit_ids, miss_ids, hit_score=0.70, miss_score=0.75)

        result = await evaluate_cache_drift(
            project_id=uuid.uuid4(),
            feature="search",
            window_hours=24,
            langfuse=langfuse,
            drift_threshold=0.15,
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_cache_drift_returns_empty_when_insufficient_hit_samples(self):
        """evaluate_cache_drift returns [] when fewer than _MIN_SAMPLES cache-hit traces."""
        from rules.cache_drift import evaluate_cache_drift

        # Only 3 cache-hit traces (below _MIN_SAMPLES=5)
        hit_ids = [str(uuid.uuid4()) for _ in range(3)]
        miss_ids = [str(uuid.uuid4()) for _ in range(10)]
        langfuse = self._make_langfuse(hit_ids, miss_ids, hit_score=0.6, miss_score=0.9)

        result = await evaluate_cache_drift(
            project_id=uuid.uuid4(),
            feature="search",
            window_hours=24,
            langfuse=langfuse,
            drift_threshold=0.15,
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_cache_drift_returns_empty_when_no_traces(self):
        """evaluate_cache_drift returns [] when Langfuse returns no traces."""
        from rules.cache_drift import evaluate_cache_drift

        langfuse = MagicMock()
        trace_list_result = MagicMock()
        trace_list_result.data = []
        langfuse.trace.list = AsyncMock(return_value=trace_list_result)

        result = await evaluate_cache_drift(
            project_id=uuid.uuid4(),
            feature="search",
            window_hours=24,
            langfuse=langfuse,
        )

        assert result == []

    @pytest.mark.asyncio
    async def test_cache_drift_proposed_threshold_increments_by_0_02(self):
        """proposed_threshold = SIMILARITY_THRESHOLD env var + 0.02."""
        import os
        from rules.cache_drift import evaluate_cache_drift

        hit_ids = [str(uuid.uuid4()) for _ in range(5)]
        miss_ids = [str(uuid.uuid4()) for _ in range(5)]
        langfuse = self._make_langfuse(hit_ids, miss_ids, hit_score=0.6, miss_score=0.9)

        # Set current threshold to 0.92 (default)
        original_env = os.environ.pop("SIMILARITY_THRESHOLD", None)
        try:
            result = await evaluate_cache_drift(
                project_id=uuid.uuid4(),
                feature="checkout",
                window_hours=24,
                langfuse=langfuse,
                drift_threshold=0.10,
            )
            assert len(result) == 1
            proposed = result[0].payload["proposed_threshold"]
            assert abs(proposed - 0.94) < 0.001, f"expected 0.94 (0.92+0.02), got {proposed}"
        finally:
            if original_env is not None:
                os.environ["SIMILARITY_THRESHOLD"] = original_env


# ---------------------------------------------------------------------------
# New trigger-quality gates (audit fixes)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_model_downgrade_skips_below_min_obs():
    """model_downgrade must NOT fire on a handful of calls even at 100% frontier."""
    from rules.model_downgrade import evaluate_model_downgrade

    trace_id = str(uuid.uuid4())

    def make_obs(model):
        o = MagicMock()
        o.trace_id = trace_id
        o.provided_model_name = model
        return o

    mock_trace_result = MagicMock()
    mock_trace_result.data = [MagicMock(id=trace_id)]
    mock_obs_result = MagicMock()
    mock_obs_result.data = [make_obs("gpt-5.6-terra")] * 10  # 100% frontier but only 10 obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_trace_result)
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_model_downgrade(
        project_id=uuid.uuid4(),
        feature="summarize",
        window_hours=24,
        economics_client=AsyncMock(spec=httpx.AsyncClient),
        langfuse=langfuse,
    )
    assert result == []  # below MODEL_DOWNGRADE_MIN_OBS (30)


@pytest.mark.asyncio
async def test_batch_candidate_vetoes_latency_sensitive_sla():
    """batch_candidate must NOT recommend Batch API when a latency-sensitive SLA tag is present."""
    from rules.batch_candidate import evaluate_batch_candidate

    def make_trace():
        t = MagicMock()
        t.tags = [
            "ae.project:proj-1",
            "ae.feature:reports",
            "ae.usecase:nightly_report",
            "ae.latency_sla:realtime",  # veto
        ]
        return t

    mock_result = MagicMock()
    mock_result.data = [make_trace() for _ in range(5)]

    empty_obs = MagicMock()
    empty_obs.data = []
    empty_obs.meta = MagicMock()
    empty_obs.meta.cursor = None

    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)
    langfuse.observations = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=empty_obs)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(), feature="reports", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_enable_cache_volume_fallback_when_content_absent():
    """With content dropped (prod/PII), enable_cache falls back to a volume gate
    and flags low_confidence."""
    from rules.enable_cache import evaluate_enable_cache

    def make_trace():
        t = MagicMock()
        t.metadata = {}  # no cache_hit
        t.tags = ["ae.project:proj-1", "ae.feature:chat"]
        t.input = None  # content dropped at Collector
        return t

    mock_result = MagicMock()
    mock_result.data = [make_trace() for _ in range(60)]  # >= CACHE_MIN_VOLUME (50)
    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)

    result = await evaluate_enable_cache(
        project_id=uuid.uuid4(), feature="chat", window_hours=24, langfuse=langfuse,
    )
    assert len(result) == 1
    assert result[0].payload["low_confidence"] is True
    assert result[0].payload["repeated_intent_rate"] is None


@pytest.mark.asyncio
async def test_enable_cache_volume_fallback_skips_below_volume():
    """Content absent AND traffic below volume floor → no action item."""
    from rules.enable_cache import evaluate_enable_cache

    def make_trace():
        t = MagicMock()
        t.metadata = {}
        t.tags = ["ae.project:proj-1", "ae.feature:chat"]
        t.input = None
        return t

    mock_result = MagicMock()
    mock_result.data = [make_trace() for _ in range(10)]  # < CACHE_MIN_VOLUME (50)
    langfuse = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=mock_result)

    result = await evaluate_enable_cache(
        project_id=uuid.uuid4(), feature="chat", window_hours=24, langfuse=langfuse,
    )
    assert result == []


def test_welch_t_significance():
    """welch_t: positive for mean(a)>mean(b); inf on zero-variance separated means."""
    from rules._langfuse_util import welch_t

    assert welch_t([0.9, 0.91, 0.89], [0.6, 0.61, 0.59]) > 2.0
    # zero variance, separated means → infinitely significant
    import math
    assert welch_t([0.9] * 5, [0.6] * 5) == math.inf
    # identical means → no signal
    assert welch_t([0.5] * 5, [0.5] * 5) is None
    # too few samples
    assert welch_t([0.5], [0.6]) is None


def test_all_rules_wired_into_scheduler():
    """Hygiene: every evaluate_* rule module must be imported by the scheduler,
    so a new rule file can't be silently left unwired."""
    import importlib
    import pkgutil

    import rules
    import scheduler

    rule_modules = [
        name for _, name, _ in pkgutil.iter_modules(rules.__path__)
        if not name.startswith("_")
    ]
    # 14 rules expected: the original 8 plus reasoning_effort_tuning,
    # verbose_output_detection, multi_agent_context_optimization,
    # multi_agent_orchestration_optimization, swarm_duplicate_work_detection,
    # multi_agent_optimization.
    assert len(rule_modules) == 14, f"expected 14 rule modules, found {rule_modules}"

    sched_src = scheduler  # functions imported as module-level names
    for mod_name in rule_modules:
        mod = importlib.import_module(f"rules.{mod_name}")
        eval_fns = [n for n in dir(mod) if n.startswith("evaluate_")]
        assert eval_fns, f"rule module {mod_name} has no evaluate_* function"
        for fn in eval_fns:
            assert hasattr(sched_src, fn), f"{fn} from rules.{mod_name} not wired into scheduler"


# ---------------------------------------------------------------------------
# Dedup — remains xfail (Plan 03)
# ---------------------------------------------------------------------------


@pytest.mark.xfail(strict=False, reason="db.dedup_check not wired into test (Plan 03)")
@pytest.mark.asyncio
async def test_dedup_suppresses_duplicate():
    """AI-01: second rule fire for same (project_id, kind, scope_hash) does not insert."""
    from db import dedup_check
    assert False, "not implemented"


# ---------------------------------------------------------------------------
# Smoke test for domain model (already passing)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# New rules: reasoning_effort_tuning, verbose_output_detection,
# multi_agent_context_optimization, multi_agent_orchestration_optimization,
# swarm_duplicate_work_detection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evaluate_reasoning_effort_tuning_triggers_on_high_reasoning_share():
    from rules.reasoning_effort_tuning import evaluate_reasoning_effort_tuning

    def make_obs(trace_id):
        o = MagicMock()
        o.trace_id = trace_id
        o.provided_model_name = "gpt-5.6-sol"
        # reasoning tokens dominate output tokens -> high reasoning share.
        o.usage_details = {"reasoning_tokens": 4000, "output": 50, "input": 200}
        return o

    mock_obs_result = MagicMock()
    mock_obs_result.data = [make_obs(str(uuid.uuid4())) for _ in range(40)]
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_reasoning_effort_tuning(
        project_id=uuid.uuid4(), feature="classify", window_hours=24, langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "reasoning_effort_tuning"
    assert result[0].quality_risk == "none"
    assert result[0].payload["routing_update"]["effort_from"] == "high"
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]
    assert band["mid"] > 0


@pytest.mark.asyncio
async def test_evaluate_reasoning_effort_tuning_no_signal_without_reasoning_tokens():
    """No provider-reported reasoning_tokens key anywhere -> no reliable signal -> []."""
    from rules.reasoning_effort_tuning import evaluate_reasoning_effort_tuning

    def make_obs(trace_id):
        o = MagicMock()
        o.trace_id = trace_id
        o.provided_model_name = "gpt-5.6-sol"
        o.usage_details = {"input": 200, "output": 50}  # no reasoning key at all
        return o

    mock_obs_result = MagicMock()
    mock_obs_result.data = [make_obs(str(uuid.uuid4())) for _ in range(40)]
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_reasoning_effort_tuning(
        project_id=uuid.uuid4(), feature="classify", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_reasoning_effort_tuning_returns_empty_on_error():
    from rules.reasoning_effort_tuning import evaluate_reasoning_effort_tuning

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(side_effect=Exception("boom"))

    result = await evaluate_reasoning_effort_tuning(
        project_id=uuid.uuid4(), feature="classify", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_verbose_output_detection_triggers_on_heavy_preamble():
    from rules.verbose_output_detection import evaluate_verbose_output_detection

    def make_obs(trace_id):
        o = MagicMock()
        o.trace_id = trace_id
        o.provided_model_name = "gpt-5.6-sol"
        o.usage_details = {"input": 100, "output": 2000}
        # ~80% of the string is prose wrapper around a small JSON payload.
        wrapper = "Sure thing! Here is the JSON you requested below, let me know if anything else is needed. " * 3
        o.output = wrapper + '{"result": "ok"}' + " Let me know if you need anything else!"
        return o

    mock_obs_result = MagicMock()
    mock_obs_result.data = [make_obs(str(uuid.uuid4())) for _ in range(200)]
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_verbose_output_detection(
        project_id=uuid.uuid4(), feature="extract", window_hours=24, langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "verbose_output_detection"
    assert result[0].quality_risk == "none"
    assert result[0].payload["routing_update"]["recommend"] == "structured_output_mode"
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]
    assert band["mid"] > 0


@pytest.mark.asyncio
async def test_evaluate_verbose_output_detection_no_trigger_when_output_is_pure_json():
    from rules.verbose_output_detection import evaluate_verbose_output_detection

    def make_obs(trace_id):
        o = MagicMock()
        o.trace_id = trace_id
        o.provided_model_name = "gpt-5.6-sol"
        o.usage_details = {"input": 100, "output": 50}
        o.output = '{"result": "ok", "confidence": 0.98}'  # no wrapper prose
        return o

    mock_obs_result = MagicMock()
    mock_obs_result.data = [make_obs(str(uuid.uuid4())) for _ in range(40)]
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_verbose_output_detection(
        project_id=uuid.uuid4(), feature="extract", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_verbose_output_detection_returns_empty_on_error():
    from rules.verbose_output_detection import evaluate_verbose_output_detection

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(side_effect=Exception("boom"))

    result = await evaluate_verbose_output_detection(
        project_id=uuid.uuid4(), feature="extract", window_hours=24, langfuse=langfuse,
    )
    assert result == []


def _make_hierarchy_obs(trace_id, obs_id, parent_id, input_tokens, output_tokens,
                         start_time, input_text=None, output_text=None, model="gpt-5.6-sol"):
    o = MagicMock()
    o.trace_id = trace_id
    o.id = obs_id
    o.parent_observation_id = parent_id
    o.start_time = start_time
    o.usage_details = {"input": input_tokens, "output": output_tokens}
    o.input = input_text
    o.output = output_text
    o.provided_model_name = model
    return o


@pytest.mark.asyncio
async def test_evaluate_multi_agent_context_optimization_triggers_on_hop_growth():
    from rules.multi_agent_context_optimization import evaluate_multi_agent_context_optimization

    obs = []
    for i in range(60):
        trace_id = f"trace-{i}"
        parent = _make_hierarchy_obs(trace_id, f"root-{i}", None, 500, 100, i * 10)
        child = _make_hierarchy_obs(trace_id, f"child-{i}", f"root-{i}", 5000, 100, i * 10 + 1)
        obs.extend([parent, child])

    mock_obs_result = MagicMock()
    mock_obs_result.data = obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_multi_agent_context_optimization(
        project_id=uuid.uuid4(), feature="pipeline", window_hours=24, langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "multi_agent_context_optimization"
    assert result[0].quality_risk == "none"
    assert result[0].payload["avg_hop_growth_ratio"] > 1.5
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]


@pytest.mark.asyncio
async def test_evaluate_multi_agent_context_optimization_no_trigger_single_hop():
    """Every trace is a single observation (no children) -> no multi-hop chains -> []."""
    from rules.multi_agent_context_optimization import evaluate_multi_agent_context_optimization

    obs = [
        _make_hierarchy_obs(f"trace-{i}", f"root-{i}", None, 500, 100, i)
        for i in range(25)
    ]
    mock_obs_result = MagicMock()
    mock_obs_result.data = obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_multi_agent_context_optimization(
        project_id=uuid.uuid4(), feature="pipeline", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_multi_agent_context_optimization_returns_empty_on_error():
    from rules.multi_agent_context_optimization import evaluate_multi_agent_context_optimization

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(side_effect=Exception("boom"))

    result = await evaluate_multi_agent_context_optimization(
        project_id=uuid.uuid4(), feature="pipeline", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_multi_agent_orchestration_optimization_triggers_on_duplication():
    from rules.multi_agent_orchestration_optimization import (
        evaluate_multi_agent_orchestration_optimization,
    )

    parent_text = " ".join(f"context-word-{n}" for n in range(200))

    obs = []
    for i in range(60):
        trace_id = f"trace-{i}"
        parent = _make_hierarchy_obs(
            trace_id, f"root-{i}", None, 500, 100, i * 10, input_text=parent_text,
        )
        # Child input is the full parent text verbatim plus a small task-specific suffix.
        child = _make_hierarchy_obs(
            trace_id, f"child-{i}", f"root-{i}", 5000, 100, i * 10 + 1,
            input_text=parent_text + " do-the-subtask",
        )
        obs.extend([parent, child])

    mock_obs_result = MagicMock()
    mock_obs_result.data = obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_multi_agent_orchestration_optimization(
        project_id=uuid.uuid4(), feature="pipeline", window_hours=24, langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "multi_agent_orchestration_optimization"
    assert result[0].quality_risk == "none"
    assert result[0].payload["avg_duplication_ratio"] > 0.5
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]


@pytest.mark.asyncio
async def test_evaluate_multi_agent_orchestration_optimization_no_trigger_without_overlap():
    from rules.multi_agent_orchestration_optimization import (
        evaluate_multi_agent_orchestration_optimization,
    )

    obs = []
    for i in range(25):
        trace_id = f"trace-{i}"
        parent = _make_hierarchy_obs(
            trace_id, f"root-{i}", None, 500, 100, i * 10,
            input_text=" ".join(f"parent-word-{n}" for n in range(200)),
        )
        child = _make_hierarchy_obs(
            trace_id, f"child-{i}", f"root-{i}", 520, 100, i * 10 + 1,
            input_text=" ".join(f"unrelated-word-{n}" for n in range(200)),
        )
        obs.extend([parent, child])

    mock_obs_result = MagicMock()
    mock_obs_result.data = obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_multi_agent_orchestration_optimization(
        project_id=uuid.uuid4(), feature="pipeline", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_multi_agent_orchestration_optimization_returns_empty_on_error():
    from rules.multi_agent_orchestration_optimization import (
        evaluate_multi_agent_orchestration_optimization,
    )

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(side_effect=Exception("boom"))

    result = await evaluate_multi_agent_orchestration_optimization(
        project_id=uuid.uuid4(), feature="pipeline", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_swarm_duplicate_work_detection_triggers_on_sibling_similarity():
    from rules.swarm_duplicate_work_detection import evaluate_swarm_duplicate_work_detection

    shared_output = " ".join(f"extracted-entity-{n}" for n in range(200))

    obs = []
    for i in range(60):
        trace_id = f"trace-{i}"
        parent = _make_hierarchy_obs(trace_id, f"root-{i}", None, 200, 50, i * 10)
        sib_a = _make_hierarchy_obs(
            trace_id, f"sib-a-{i}", f"root-{i}", 300, 2000, i * 10 + 1, output_text=shared_output,
        )
        sib_b = _make_hierarchy_obs(
            trace_id, f"sib-b-{i}", f"root-{i}", 300, 2000, i * 10 + 2, output_text=shared_output,
        )
        obs.extend([parent, sib_a, sib_b])

    mock_obs_result = MagicMock()
    mock_obs_result.data = obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_swarm_duplicate_work_detection(
        project_id=uuid.uuid4(), feature="swarm", window_hours=24, langfuse=langfuse,
    )

    assert len(result) == 1
    assert result[0].kind == "swarm_duplicate_work_detection"
    assert result[0].quality_risk == "none"
    assert result[0].payload["avg_sibling_similarity"] > 0.6
    band = result[0].payload["savings_band"]
    assert result[0].est_savings_usd_yr == band["mid"]


@pytest.mark.asyncio
async def test_evaluate_swarm_duplicate_work_detection_no_trigger_without_duplicate_siblings():
    from rules.swarm_duplicate_work_detection import evaluate_swarm_duplicate_work_detection

    obs = []
    for i in range(25):
        trace_id = f"trace-{i}"
        parent = _make_hierarchy_obs(trace_id, f"root-{i}", None, 200, 50, i * 10)
        sib_a = _make_hierarchy_obs(
            trace_id, f"sib-a-{i}", f"root-{i}", 300, 400, i * 10 + 1,
            output_text=" ".join(f"topic-a-entity-{n}" for n in range(200)),
        )
        sib_b = _make_hierarchy_obs(
            trace_id, f"sib-b-{i}", f"root-{i}", 300, 400, i * 10 + 2,
            output_text=" ".join(f"topic-b-entity-{n}" for n in range(200)),
        )
        obs.extend([parent, sib_a, sib_b])

    mock_obs_result = MagicMock()
    mock_obs_result.data = obs
    mock_obs_result.meta = MagicMock(cursor=None)

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(return_value=mock_obs_result)

    result = await evaluate_swarm_duplicate_work_detection(
        project_id=uuid.uuid4(), feature="swarm", window_hours=24, langfuse=langfuse,
    )
    assert result == []


@pytest.mark.asyncio
async def test_evaluate_swarm_duplicate_work_detection_returns_empty_on_error():
    from rules.swarm_duplicate_work_detection import evaluate_swarm_duplicate_work_detection

    langfuse = AsyncMock()
    langfuse.observations.get_many = AsyncMock(side_effect=Exception("boom"))

    result = await evaluate_swarm_duplicate_work_detection(
        project_id=uuid.uuid4(), feature="swarm", window_hours=24, langfuse=langfuse,
    )
    assert result == []


def test_action_item_fields():
    """AI-02: ActionItemCandidate has est_savings_usd_yr, quality_risk, payload fields."""
    from models.domain import ActionItemCandidate, compute_scope_hash
    import uuid

    scope = {"feature": "cart"}
    item = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        kind="runaway_risk",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=0.0,
        quality_risk="none",
        payload={"max_budget": 1.0, "budget_duration": "1d"},
    )
    assert item.est_savings_usd_yr == 0.0
    assert item.quality_risk == "none"
    assert "max_budget" in item.payload
