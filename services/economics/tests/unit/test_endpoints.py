"""Endpoint contract tests via FastAPI TestClient.

Uses mock_langfuse fixture from conftest.py (AsyncMock of AsyncLangfuseAPI).
Tests verify the REST contract: status codes, response shape, and key
business-logic outcomes visible in the HTTP response.

All Langfuse API calls are mocked — no live Langfuse credentials required.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
import pytest


# ─── 422 validation: missing required params ─────────────────────────────────

def test_cost_per_task_missing_params(test_client):
    resp = test_client.get("/metrics/cost-per-task")
    assert resp.status_code == 422


def test_cost_per_outcome_missing_params(test_client):
    resp = test_client.get("/metrics/cost-per-outcome")
    assert resp.status_code == 422


def test_tail_risk_missing_params(test_client):
    resp = test_client.get("/metrics/tail-risk")
    assert resp.status_code == 422


def test_trend_missing_params(test_client):
    resp = test_client.get("/metrics/trend")
    assert resp.status_code == 422


# ─── Happy path: cost-per-task ───────────────────────────────────────────────

def test_cost_per_task_returns_200(test_client, mock_langfuse):
    mock_trace = MagicMock()
    mock_trace.id = "trace-1"
    mock_trace.total_cost = 0.02
    meta = MagicMock()
    meta.total_pages = 1
    mock_langfuse.trace.list = AsyncMock(
        return_value=MagicMock(data=[mock_trace], meta=meta)
    )

    resp = test_client.get(
        "/metrics/cost-per-task",
        params={"project": "myproj", "feature": "search",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["project"] == "myproj"
    assert body["feature"] == "search"
    assert body["task_count"] == 1
    assert body["cost_per_task_usd"] == pytest.approx(0.02)
    assert body["truncated"] is False


def test_cost_per_task_no_traces_returns_null(test_client, mock_langfuse):
    meta = MagicMock()
    meta.total_pages = 1
    mock_langfuse.trace.list = AsyncMock(
        return_value=MagicMock(data=[], meta=meta)
    )
    resp = test_client.get(
        "/metrics/cost-per-task",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    assert resp.json()["cost_per_task_usd"] is None


# ─── Happy path: cost-per-outcome ────────────────────────────────────────────

def test_cost_per_outcome_null_when_no_scores(test_client, mock_langfuse):
    """D-09: null returned when no outcome scores exist, with note."""
    meta_traces = MagicMock()
    meta_traces.total_pages = 1
    mock_langfuse.trace.list = AsyncMock(
        return_value=MagicMock(data=[], meta=meta_traces)
    )
    meta_scores = MagicMock()
    meta_scores.total_pages = 1
    mock_langfuse.scores.get_many = AsyncMock(
        return_value=MagicMock(data=[], meta=meta_scores)
    )

    resp = test_client.get(
        "/metrics/cost-per-outcome",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["cost_per_outcome_usd"] is None
    assert body["note"] == "no outcome scores in window"


def test_cost_per_outcome_default_threshold_is_0_7(test_client, mock_langfuse):
    """D-08: outcome_threshold defaults to 0.7."""
    meta = MagicMock()
    meta.total_pages = 1
    mock_langfuse.trace.list = AsyncMock(return_value=MagicMock(data=[], meta=meta))
    mock_langfuse.scores.get_many = AsyncMock(return_value=MagicMock(data=[], meta=meta))

    resp = test_client.get(
        "/metrics/cost-per-outcome",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    assert resp.json()["outcome_threshold"] == pytest.approx(0.7)


# ─── Happy path: tail-risk ───────────────────────────────────────────────────

def test_tail_risk_returns_200_with_tail_fields(test_client, mock_langfuse):
    traces = [MagicMock(id=f"t{i}", total_cost=0.01, metadata={}) for i in range(10)]
    meta = MagicMock()
    meta.total_pages = 1
    mock_langfuse.trace.list = AsyncMock(return_value=MagicMock(data=traces, meta=meta))
    meta_scores = MagicMock()
    meta_scores.total_pages = 1
    mock_langfuse.scores.get_many = AsyncMock(return_value=MagicMock(data=[], meta=meta_scores))

    resp = test_client.get(
        "/metrics/tail-risk",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "p50_cost_usd" in body
    assert "tail_ratio" in body
    assert "tail_alert" in body
    assert "guardrail_alert" in body
    assert body["tail_ratio_threshold"] == pytest.approx(10.0)


def test_tail_risk_default_threshold_is_10(test_client, mock_langfuse):
    """D-10: tail_ratio_threshold defaults to 10.0."""
    meta = MagicMock()
    meta.total_pages = 1
    mock_langfuse.trace.list = AsyncMock(return_value=MagicMock(data=[], meta=meta))
    mock_langfuse.scores.get_many = AsyncMock(return_value=MagicMock(data=[], meta=meta))

    resp = test_client.get(
        "/metrics/tail-risk",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    assert resp.json()["tail_ratio_threshold"] == pytest.approx(10.0)


# ─── Happy path: trend ───────────────────────────────────────────────────────

def test_trend_returns_200_with_classification(test_client, mock_langfuse):
    metrics_response = MagicMock()
    metrics_response.data = [{"totalCost_sum": 0.10, "totalTokens_sum": 1000}]
    mock_langfuse.metrics.metrics = AsyncMock(return_value=metrics_response)

    resp = test_client.get(
        "/metrics/trend",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["classification"] in ("HEALTHY", "DECAY", "INSUFFICIENT_DATA")
    assert "cost_growth_pct" in body


def test_trend_insufficient_data_when_metrics_empty(test_client, mock_langfuse):
    metrics_response = MagicMock()
    metrics_response.data = []
    mock_langfuse.metrics.metrics = AsyncMock(return_value=metrics_response)

    resp = test_client.get(
        "/metrics/trend",
        params={"project": "p", "feature": "f",
                "from": "2024-01-01T00:00:00Z", "to": "2024-01-02T00:00:00Z"},
    )
    assert resp.status_code == 200
    assert resp.json()["classification"] == "INSUFFICIENT_DATA"
