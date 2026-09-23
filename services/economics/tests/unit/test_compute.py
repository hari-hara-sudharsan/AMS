"""Unit tests for compute.py — pure functions for AN-01..AN-04.

All tests use MagicMock for TraceWithDetails (not real Langfuse objects)
since compute.py only accesses .id, .total_cost, and .metadata attributes.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def _make_trace(id: str, total_cost: float | None, metadata: dict | None = None) -> MagicMock:
    t = MagicMock()
    t.id = id
    t.total_cost = total_cost
    t.metadata = metadata or {}
    return t


# ─── AN-01: cost_per_task ────────────────────────────────────────────────────

class TestCostPerTask:
    def test_basic_average(self):
        from compute import cost_per_task
        traces = [_make_trace("t1", 0.01), _make_trace("t2", 0.03)]
        r = cost_per_task(traces)
        assert r["cost_per_task_usd"] == pytest.approx(0.02)
        assert r["task_count"] == 2
        assert r["total_cost_usd"] == pytest.approx(0.04)

    def test_empty_traces_returns_null(self):
        from compute import cost_per_task
        r = cost_per_task([])
        assert r["cost_per_task_usd"] is None
        assert r["task_count"] == 0
        assert r["total_cost_usd"] == 0.0

    def test_none_cost_traces_excluded_from_sum(self):
        """Traces with total_cost=None contribute 0 to total but count toward task_count."""
        from compute import cost_per_task
        traces = [_make_trace("t1", None), _make_trace("t2", 0.02)]
        r = cost_per_task(traces)
        assert r["task_count"] == 2
        assert r["total_cost_usd"] == pytest.approx(0.02)
        # cost_per_task = 0.02 / 2 = 0.01
        assert r["cost_per_task_usd"] == pytest.approx(0.01)

    def test_single_trace(self):
        from compute import cost_per_task
        r = cost_per_task([_make_trace("t1", 0.05)])
        assert r["cost_per_task_usd"] == pytest.approx(0.05)
        assert r["task_count"] == 1


# ─── AN-02: cost_per_outcome ─────────────────────────────────────────────────

class TestCostPerOutcome:
    def test_null_when_no_outcome_scores(self):
        """D-09: null is the clean absence signal, not 0.0."""
        from compute import cost_per_outcome
        r = cost_per_outcome(traces=[], outcome_trace_ids=set())
        assert r["cost_per_outcome_usd"] is None
        assert r["note"] == "no outcome scores in window"
        assert r["successful_task_count"] == 0

    def test_filters_to_matching_traces_only(self):
        from compute import cost_per_outcome
        traces = [
            _make_trace("t1", 0.02),
            _make_trace("t2", 0.04),
            _make_trace("t3", 0.10),  # no outcome score — should be excluded
        ]
        r = cost_per_outcome(traces, outcome_trace_ids={"t1", "t2"})
        assert r["successful_task_count"] == 2
        assert r["cost_per_outcome_usd"] == pytest.approx(0.03)
        assert r["total_cost_usd_successful"] == pytest.approx(0.06)

    def test_outcome_trace_ids_not_in_traces(self):
        """Scores exist but corresponding traces were not fetched (edge case)."""
        from compute import cost_per_outcome
        traces = [_make_trace("t1", 0.02)]
        r = cost_per_outcome(traces, outcome_trace_ids={"t-unknown"})
        # t-unknown not in traces list → successful_task_count = 0
        assert r["successful_task_count"] == 0
        assert r["cost_per_outcome_usd"] is None

    def test_distinct_from_cost_per_task(self):
        """AN-02 success criteria: cost_per_outcome distinct from cost_per_task."""
        from compute import cost_per_task, cost_per_outcome
        traces = [
            _make_trace("t1", 0.01),  # outcome score exists
            _make_trace("t2", 0.20),  # no outcome score (expensive failure)
        ]
        cpt = cost_per_task(traces)
        cpo = cost_per_outcome(traces, outcome_trace_ids={"t1"})
        # cost_per_task = 0.21 / 2 = 0.105
        # cost_per_outcome = 0.01 / 1 = 0.01
        assert cpt["cost_per_task_usd"] != cpo["cost_per_outcome_usd"]


# ─── AN-03: tail_risk ────────────────────────────────────────────────────────

class TestTailRisk:
    def test_alert_on_high_ratio(self):
        """tail_alert fires when P99/P50 > threshold."""
        from compute import tail_risk
        # 99 cheap + 1 expensive = extreme tail
        traces = [_make_trace(f"t{i}", 0.001) for i in range(99)]
        traces.append(_make_trace("t99", 1.0))
        r = tail_risk(traces, guardrail_breached=False, tail_ratio_threshold=2.0)
        assert r["tail_alert"] is True
        assert r["tail_ratio"] is not None
        assert r["tail_ratio"] > 2.0

    def test_no_alert_when_ratio_below_threshold(self):
        from compute import tail_risk
        traces = [_make_trace(f"t{i}", 0.01) for i in range(100)]
        r = tail_risk(traces, guardrail_breached=False, tail_ratio_threshold=10.0)
        # Uniform costs → P99/P50 = 1.0 << 10.0
        assert r["tail_alert"] is False

    def test_guardrail_breach_triggers_alert_regardless_of_ratio(self):
        """D-10: guardrail_breached OR tail_ratio > threshold."""
        from compute import tail_risk
        traces = [_make_trace(f"t{i}", 0.01) for i in range(100)]
        r = tail_risk(traces, guardrail_breached=True, tail_ratio_threshold=10.0)
        assert r["tail_alert"] is True
        assert r["guardrail_alert"] is True

    def test_empty_traces_returns_nulls(self):
        from compute import tail_risk
        r = tail_risk([], guardrail_breached=False)
        assert r["p50_cost_usd"] is None
        assert r["p99_cost_usd"] is None
        assert r["tail_ratio"] is None
        assert r["tail_alert"] is False

    def test_single_trace_percentiles_all_equal(self):
        from compute import tail_risk
        r = tail_risk([_make_trace("t1", 0.05)], guardrail_breached=False)
        assert r["p50_cost_usd"] == pytest.approx(0.05)
        assert r["p99_cost_usd"] == pytest.approx(0.05)
        # tail_ratio = p99/p50 = 1.0 — below any threshold
        assert r["tail_ratio"] == pytest.approx(1.0)
        assert r["tail_alert"] is False

    def test_tail_ratio_null_when_p50_is_zero(self):
        """Avoid division by zero when all traces have 0.0 cost."""
        from compute import tail_risk
        traces = [_make_trace(f"t{i}", 0.0) for i in range(10)]
        r = tail_risk(traces, guardrail_breached=False)
        assert r["tail_ratio"] is None


# ─── AN-04: unit_trend ───────────────────────────────────────────────────────

class TestUnitTrend:
    def test_healthy_when_cost_falls_usage_grows(self):
        from compute import unit_trend
        r = unit_trend(
            cost_current=0.008, cost_previous=0.010,
            tokens_current=1200, tokens_previous=1000,
        )
        assert r["classification"] == "HEALTHY"
        assert r["cost_growth_pct"] == pytest.approx(-20.0)
        assert r["usage_growth_pct"] == pytest.approx(20.0)

    def test_decay_when_cost_rises(self):
        from compute import unit_trend
        r = unit_trend(
            cost_current=0.015, cost_previous=0.010,
            tokens_current=1200, tokens_previous=1000,
        )
        assert r["classification"] == "DECAY"

    def test_healthy_when_cost_and_usage_grow_equally(self):
        """Cost growth == usage growth → HEALTHY (cost not outpacing usage, §6.4)."""
        from compute import unit_trend
        r = unit_trend(
            cost_current=0.011, cost_previous=0.010,
            tokens_current=1100, tokens_previous=1000,
        )
        # cost_growth = 10%, usage_growth = 10% → cost NOT outpacing → HEALTHY
        assert r["classification"] == "HEALTHY"

    def test_insufficient_data_when_any_null(self):
        from compute import unit_trend
        r = unit_trend(None, None, None, None)
        assert r["classification"] == "INSUFFICIENT_DATA"
        assert r["cost_growth_pct"] is None

    def test_insufficient_data_when_one_null(self):
        from compute import unit_trend
        r = unit_trend(0.01, None, 1000, 900)
        assert r["classification"] == "INSUFFICIENT_DATA"

    def test_zero_previous_tokens_returns_insufficient_data(self):
        """Zero previous tokens → usage_growth_pct=None → INSUFFICIENT_DATA."""
        from compute import unit_trend
        r = unit_trend(0.01, 0.01, 100, 0)
        assert r["usage_growth_pct"] is None
        assert r["classification"] == "INSUFFICIENT_DATA"

    def test_zero_previous_cost_returns_insufficient_data(self):
        """Zero previous cost → cost_growth_pct=None → INSUFFICIENT_DATA."""
        from compute import unit_trend
        r = unit_trend(0.01, 0.0, 1000, 900)
        assert r["cost_growth_pct"] is None
        assert r["classification"] == "INSUFFICIENT_DATA"
