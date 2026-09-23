"""Unit tests for fetchers.py data access functions."""
import pytest
from unittest.mock import AsyncMock, MagicMock
from datetime import datetime, timezone


@pytest.fixture
def client():
    c = AsyncMock()
    c.trace = AsyncMock()
    c.trace.list = AsyncMock()
    c.scores = AsyncMock()
    c.scores.get_many = AsyncMock()
    c.metrics = AsyncMock()
    c.metrics.metrics = AsyncMock()
    return c


@pytest.mark.asyncio
async def test_fetch_traces_single_page(client):
    from fetchers import fetch_traces
    mock_trace = MagicMock()
    mock_trace.id = "trace-1"
    mock_trace.total_cost = 0.01
    meta = MagicMock()
    meta.total_pages = 1
    client.trace.list.return_value = MagicMock(data=[mock_trace], meta=meta)
    traces, truncated = await fetch_traces(
        client, "proj", "feat",
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    assert len(traces) == 1
    assert truncated is False


@pytest.mark.asyncio
async def test_fetch_traces_truncated_at_1000(client):
    from fetchers import fetch_traces
    # Simulate 15 pages of 100 traces = 1500 > 1000 cap
    traces_page = [MagicMock(id=f"t{i}", total_cost=0.001) for i in range(100)]
    meta = MagicMock()
    meta.total_pages = 15
    client.trace.list.return_value = MagicMock(data=traces_page, meta=meta)
    traces, truncated = await fetch_traces(
        client, "proj", "feat",
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    assert len(traces) == 1000
    assert truncated is True


@pytest.mark.asyncio
async def test_fetch_traces_uses_prefixed_tags(client):
    from fetchers import fetch_traces
    meta = MagicMock()
    meta.total_pages = 1
    client.trace.list.return_value = MagicMock(data=[], meta=meta)
    await fetch_traces(
        client, "myproject", "myfeat",
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    call_kwargs = client.trace.list.call_args.kwargs
    assert "ae.project:myproject" in call_kwargs["tags"]
    assert "ae.feature:myfeat" in call_kwargs["tags"]


@pytest.mark.asyncio
async def test_fetch_traces_uses_core_metrics_fields(client):
    from fetchers import fetch_traces
    meta = MagicMock()
    meta.total_pages = 1
    client.trace.list.return_value = MagicMock(data=[], meta=meta)
    await fetch_traces(
        client, "proj", "feat",
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    call_kwargs = client.trace.list.call_args.kwargs
    assert call_kwargs.get("fields") == "core,metrics"


@pytest.mark.asyncio
async def test_fetch_outcome_scores_returns_dict(client):
    from fetchers import fetch_outcome_scores
    mock_score = MagicMock()
    mock_score.trace_id = "trace-abc"
    mock_score.value = 0.9
    meta = MagicMock()
    meta.total_pages = 1
    client.scores.get_many.return_value = MagicMock(data=[mock_score], meta=meta)
    result = await fetch_outcome_scores(
        client, datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    assert result == {"trace-abc": 0.9}


@pytest.mark.asyncio
async def test_fetch_outcome_scores_empty_returns_empty_dict(client):
    from fetchers import fetch_outcome_scores
    meta = MagicMock()
    meta.total_pages = 1
    client.scores.get_many.return_value = MagicMock(data=[], meta=meta)
    result = await fetch_outcome_scores(
        client, datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    assert result == {}


@pytest.mark.asyncio
async def test_fetch_outcome_scores_respects_page_size_limit(client):
    """Scores API max limit is 100 (Pitfall 5)."""
    from fetchers import fetch_outcome_scores, _PAGE_SIZE
    meta = MagicMock()
    meta.total_pages = 1
    client.scores.get_many.return_value = MagicMock(data=[], meta=meta)
    await fetch_outcome_scores(
        client, datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    call_kwargs = client.scores.get_many.call_args.kwargs
    assert call_kwargs.get("limit") <= 100


@pytest.mark.asyncio
async def test_fetch_guardrail_breaches_returns_set(client):
    from fetchers import fetch_guardrail_breaches
    mock_score = MagicMock()
    mock_score.trace_id = "breach-trace-1"
    meta = MagicMock()
    meta.total_pages = 1
    client.scores.get_many.return_value = MagicMock(data=[mock_score], meta=meta)
    result = await fetch_guardrail_breaches(
        client, datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    assert isinstance(result, set)
    assert "breach-trace-1" in result


@pytest.mark.asyncio
async def test_fetch_guardrail_breaches_empty_returns_empty_set(client):
    from fetchers import fetch_guardrail_breaches
    meta = MagicMock()
    meta.total_pages = 1
    client.scores.get_many.return_value = MagicMock(data=[], meta=meta)
    result = await fetch_guardrail_breaches(
        client, datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    assert result == set()


def test_normalize_metrics_v2_flat_shape():
    from fetchers import _normalize_metrics_v2
    data = [{"totalCost_p99": 0.5, "totalCost_p50": 0.01, "count_count": 42}]
    result = _normalize_metrics_v2(data)
    assert result["totalCost_p99"] == 0.5


def test_normalize_metrics_v2_nested_shape():
    from fetchers import _normalize_metrics_v2
    data = [
        {"metric": "totalCost", "aggregation": "p99", "value": 0.5},
        {"metric": "totalCost", "aggregation": "p50", "value": 0.01},
    ]
    result = _normalize_metrics_v2(data)
    assert result["totalCost_p99"] == 0.5
    assert result["totalCost_p50"] == 0.01


def test_normalize_metrics_v2_empty():
    from fetchers import _normalize_metrics_v2
    assert _normalize_metrics_v2([]) == {}


def test_normalize_metrics_v2_nested_shape_all_aggregations():
    from fetchers import _normalize_metrics_v2
    data = [
        {"metric": "totalCost", "aggregation": "p95", "value": 0.08},
        {"metric": "totalCost", "aggregation": "max", "value": 1.0},
        {"metric": "count", "aggregation": "count", "value": 100},
    ]
    result = _normalize_metrics_v2(data)
    assert result["totalCost_p95"] == 0.08
    assert result["totalCost_max"] == 1.0
    assert result["count_count"] == 100


@pytest.mark.asyncio
async def test_fetch_tail_risk_metrics_v2_uses_observations_view(client):
    from fetchers import fetch_tail_risk_metrics_v2
    import json
    mock_response = MagicMock()
    mock_response.data = []
    client.metrics.metrics.return_value = mock_response
    await fetch_tail_risk_metrics_v2(
        client, "proj", "feat",
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    call_kwargs = client.metrics.metrics.call_args.kwargs
    query = json.loads(call_kwargs["query"])
    assert query["view"] == "observations"


@pytest.mark.asyncio
async def test_fetch_trend_metrics_v2_uses_observations_view(client):
    from fetchers import fetch_trend_metrics_v2
    import json
    mock_response = MagicMock()
    mock_response.data = []
    client.metrics.metrics.return_value = mock_response
    await fetch_trend_metrics_v2(
        client, "proj", "feat",
        datetime(2024, 1, 1, tzinfo=timezone.utc),
        datetime(2024, 1, 2, tzinfo=timezone.utc)
    )
    call_kwargs = client.metrics.metrics.call_args.kwargs
    query = json.loads(call_kwargs["query"])
    assert query["view"] == "observations"
