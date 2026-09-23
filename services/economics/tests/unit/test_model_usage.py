"""Unit tests for the Model Usage normalizer (_normalize_model_usage_rows).

Covers the metrics added for the overview Model Usage chart: per-model call
counts (additive), per-bucket latency, and non-additive p95 latency sourced from
the separate non-bucketed query.
"""
from __future__ import annotations

from domains.usage.router import _normalize_model_usage_rows


def _bucketed_rows():
    # Two models across two day buckets, Metrics-V2 key shapes.
    return [
        {"providedModelName": "azure/gpt-5.6-terra", "time_dimension": "2026-06-29",
         "sum_totalCost": 2.0, "sum_totalTokens": "1000", "count_count": "10", "p95_latency": 900.0},
        {"providedModelName": "azure/gpt-5.6-terra", "time_dimension": "2026-06-30",
         "sum_totalCost": 3.0, "sum_totalTokens": "1500", "count_count": "5", "p95_latency": 1100.0},
        {"providedModelName": "gpt-5.6-luna", "time_dimension": "2026-06-29",
         "sum_totalCost": 0.5, "sum_totalTokens": "2000", "count_count": "20", "p95_latency": 300.0},
    ]


def test_additive_totals_and_calls():
    p95 = {"azure/gpt-5.6-terra": 1200.0, "gpt-5.6-luna": 350.0, "": 1150.0}
    out = _normalize_model_usage_rows(_bucketed_rows(), "day", p95)

    by = {m["model"]: m for m in out["models"]}
    assert by["azure/gpt-5.6-terra"]["cost"] == 5.0
    assert by["azure/gpt-5.6-terra"]["tokens"] == 2500
    assert by["azure/gpt-5.6-terra"]["calls"] == 15
    assert by["gpt-5.6-luna"]["calls"] == 20

    # Grand totals are additive sums (cost/tokens/calls).
    assert out["totals"]["cost"] == 5.5
    assert out["totals"]["tokens"] == 4500
    assert out["totals"]["calls"] == 35


def test_p95_latency_is_non_additive_from_map():
    p95 = {"azure/gpt-5.6-terra": 1200.0, "gpt-5.6-luna": 350.0, "": 1150.0}
    out = _normalize_model_usage_rows(_bucketed_rows(), "day", p95)
    by = {m["model"]: m for m in out["models"]}

    # Per-model p95 comes from the non-bucketed map, NOT summed across buckets.
    assert by["azure/gpt-5.6-terra"]["latencyP95"] == 1200.0
    assert by["gpt-5.6-luna"]["latencyP95"] == 350.0
    # Grand p95 from '' key.
    assert out["totals"]["latencyP95"] == 1150.0


def test_series_carries_calls_and_per_bucket_latency():
    out = _normalize_model_usage_rows(_bucketed_rows(), "day", {})
    by = {m["model"]: m for m in out["models"]}
    series = by["azure/gpt-5.6-terra"]["series"]

    assert [p["ts"] for p in series] == ["2026-06-29", "2026-06-30"]
    assert [p["calls"] for p in series] == [10, 5]
    assert [p["latencyP95"] for p in series] == [900.0, 1100.0]
    # Missing-bucket fill for the model that only appears on day 1.
    mini = by["gpt-5.6-luna"]["series"]
    assert mini[1]["calls"] == 0 and mini[1]["cost"] == 0.0


def test_missing_p95_map_defaults_to_zero():
    out = _normalize_model_usage_rows(_bucketed_rows(), "day", None)
    assert all(m["latencyP95"] == 0.0 for m in out["models"])
    assert out["totals"]["latencyP95"] == 0.0


def test_empty_rows():
    out = _normalize_model_usage_rows([], "day", {})
    assert out["models"] == []
    assert out["totals"] == {"cost": 0.0, "tokens": 0, "calls": 0, "latencyP95": 0.0}
