"""Unit tests for read_model_metrics.py (Phase 2 Postgres metric paths).

These tests use a lightweight fake async session so they need no live Postgres.
The most important guarantee verified here is that every function returns None
when no DB engine is configured, which is what makes the endpoints fall back to
Langfuse transparently (and keeps the DB-less unit suite green).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

import read_model_metrics as rmm


# --- Fakes -----------------------------------------------------------------


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def one(self):
        return self._rows[0]

    def all(self):
        return list(self._rows)


class _FakeSession:
    """Returns the queued result sets in order, one per execute() call."""

    def __init__(self, results):
        self._results = list(results)
        self._i = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, *args, **kwargs):
        result = self._results[self._i]
        self._i += 1
        return _FakeResult(result)


def _maker(results):
    def factory():
        return _FakeSession(results)
    return factory


FROM_DT = datetime(2026, 6, 1, tzinfo=timezone.utc)
TO_DT = datetime(2026, 6, 8, tzinfo=timezone.utc)
FROM_S = "2026-06-01T00:00:00+00:00"
TO_S = "2026-06-08T00:00:00+00:00"


# --- read_model_enabled flag ----------------------------------------------


def test_read_model_enabled_default_true(monkeypatch):
    monkeypatch.delenv("ECONOMICS_METRICS_SOURCE", raising=False)
    assert rmm.read_model_enabled() is True


def test_read_model_enabled_langfuse_disables(monkeypatch):
    monkeypatch.setenv("ECONOMICS_METRICS_SOURCE", "langfuse")
    assert rmm.read_model_enabled() is False


# --- None fallback when no DB (the critical guarantee) ---------------------


@pytest.mark.asyncio
async def test_all_functions_return_none_without_db(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: None)
    monkeypatch.setattr(rmm.database, "create_engine", lambda *a, **k: (None, None))

    assert await rmm.cost_per_task("p", None, FROM_S, TO_S, FROM_DT, TO_DT) is None
    assert await rmm.token_summary("p", None, FROM_S, TO_S, FROM_DT, TO_DT) is None
    assert await rmm.cost_by_feature("p", FROM_S, TO_S, FROM_DT, TO_DT) is None
    assert await rmm.model_distribution("p", None, FROM_S, TO_S, FROM_DT, TO_DT) is None
    assert await rmm.cost_trend_series("p", None, FROM_S, TO_S, FROM_DT, TO_DT) is None
    assert await rmm.tag_compliance("p", FROM_S, TO_S, FROM_DT, TO_DT) is None
    assert await rmm.cost_histogram("p", None, FROM_S, TO_S, FROM_DT, TO_DT, 10) is None


# --- cost_per_task ---------------------------------------------------------


@pytest.mark.asyncio
async def test_cost_per_task_maps_row(monkeypatch):
    rows = [[{"task_count": 3, "total_cost": Decimal("0.30")}]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.cost_per_task("proj", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert resp is not None
    assert resp.task_count == 3
    assert resp.total_cost_usd == 0.3
    assert resp.cost_per_task_usd == pytest.approx(0.1)
    assert resp.truncated is False
    assert resp.window_from == FROM_S


@pytest.mark.asyncio
async def test_cost_per_task_zero_rows_null_per_task(monkeypatch):
    rows = [[{"task_count": 0, "total_cost": Decimal("0")}]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.cost_per_task("proj", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert resp.task_count == 0
    assert resp.cost_per_task_usd is None


# --- token_summary ---------------------------------------------------------


@pytest.mark.asyncio
async def test_token_summary_maps_row(monkeypatch):
    rows = [[{"task_count": 2, "input_tokens": 100, "output_tokens": 50, "total_tokens": 150}]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.token_summary("proj", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert resp.total_tokens == 150
    assert resp.input_tokens == 100
    assert resp.output_tokens == 50
    assert resp.in_out_ratio == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_token_summary_empty_window_nulls(monkeypatch):
    rows = [[{"task_count": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.token_summary("proj", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert resp.total_tokens is None
    assert resp.input_tokens is None
    assert resp.in_out_ratio is None


# --- cost_by_feature -------------------------------------------------------


@pytest.mark.asyncio
async def test_cost_by_feature_sorted_and_pct(monkeypatch):
    rows = [[
        {"feature": "search", "task_count": 2, "cost_usd": Decimal("0.20")},
        {"feature": "summarize", "task_count": 8, "cost_usd": Decimal("0.80")},
    ]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.cost_by_feature("proj", FROM_S, TO_S, FROM_DT, TO_DT)
    # Sorted by cost desc -> summarize first.
    assert resp.features[0].feature == "summarize"
    assert resp.features[0].pct_of_total == pytest.approx(80.0)
    assert resp.features[1].feature == "search"


def test_cost_by_feature_all_projects_scope():
    scope, params = rmm._scope("all", None, include_feature=False)
    assert scope == "TRUE"
    assert params == {"project": "all"}


# --- model_distribution ----------------------------------------------------


@pytest.mark.asyncio
async def test_model_distribution_pct_calls(monkeypatch):
    rows = [[
        {"model": "gpt-5.6-terra", "call_count": 3, "cost_usd": Decimal("0.90")},
        {"model": "gpt-5.6-luna", "call_count": 1, "cost_usd": Decimal("0.10")},
    ]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.model_distribution("proj", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert resp.models[0].model == "gpt-5.6-terra"
    assert resp.models[0].pct_calls == pytest.approx(75.0)


# --- cost_trend_series -----------------------------------------------------


@pytest.mark.asyncio
async def test_cost_trend_series_buckets(monkeypatch):
    rows = [[
        {"bucket": date(2026, 6, 1), "task_count": 2, "cost_usd": Decimal("0.10"), "token_count": 100},
        {"bucket": date(2026, 6, 2), "task_count": 5, "cost_usd": Decimal("0.50"), "token_count": 400},
    ]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.cost_trend_series("proj", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert [p.date for p in resp.series] == ["2026-06-01", "2026-06-02"]
    assert resp.series[1].token_count == 400


# --- cost_histogram --------------------------------------------------------


@pytest.mark.asyncio
async def test_cost_histogram_single_value_one_bucket(monkeypatch):
    # stats query only (hi == lo path returns early, no bucket query).
    rows = [[{"n": 4, "lo": Decimal("0.05"), "hi": Decimal("0.05"), "mean": Decimal("0.05")}]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.cost_histogram("proj", None, FROM_S, TO_S, FROM_DT, TO_DT, 10)
    assert len(resp.buckets) == 1
    assert resp.buckets[0].count == 4
    assert resp.task_count == 4


@pytest.mark.asyncio
async def test_cost_histogram_empty_window(monkeypatch):
    rows = [[{"n": 0, "lo": None, "hi": None, "mean": None}]]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    resp = await rmm.cost_histogram("proj", None, FROM_S, TO_S, FROM_DT, TO_DT, 10)
    assert resp.buckets == []
    assert resp.min_cost_usd is None


@pytest.mark.asyncio
async def test_cost_histogram_multi_bucket(monkeypatch):
    # stats query, then bucket query.
    stats = [{"n": 10, "lo": Decimal("0.00"), "hi": Decimal("1.00"), "mean": Decimal("0.30")}]
    buckets = [
        {"bkt": 1, "c": 6},
        {"bkt": 2, "c": 3},
        {"bkt": 3, "c": 1},
    ]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([stats, buckets]))
    resp = await rmm.cost_histogram("proj", None, FROM_S, TO_S, FROM_DT, TO_DT, 3)
    assert len(resp.buckets) == 3
    assert resp.buckets[0].count == 6
    assert resp.buckets[0].pct_of_total == pytest.approx(60.0)
    assert resp.buckets[2].bucket_max_usd == pytest.approx(1.0)


# --- task-count consistency guard -----------------------------------------
# These verify the SQL collapses per-call rows into TASKS (via the ae.task_id
# key) BEFORE counting, so cost-per-task / tag-compliance / etc. count tasks and
# agree with the attribution/session endpoints instead of counting LLM calls.


class _SqlCapResult:
    def mappings(self):
        return self

    def one(self):
        class _Zero(dict):
            def __getitem__(self, k):
                return dict.get(self, k, 0)
        return _Zero()

    def all(self):
        return []

    def first(self):
        return None


class _SqlCapSession:
    def __init__(self, sink):
        self.sink = sink

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        self.sink.append(str(statement))
        return _SqlCapResult()


@pytest.mark.asyncio
async def test_task_level_queries_group_by_task_key(monkeypatch):
    sink: list[str] = []
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: (lambda: _SqlCapSession(sink)))

    await rmm.cost_per_task("p", None, FROM_S, TO_S, FROM_DT, TO_DT)
    cpt_sql = sink[-1].lower()
    assert "ae.task_id" in cpt_sql and "group by" in cpt_sql, "cost_per_task must count TASKS"

    sink.clear()
    await rmm.tag_compliance("p", FROM_S, TO_S, FROM_DT, TO_DT)
    assert any("ae.task_id" in s.lower() and "per_task" in s.lower() for s in sink), \
        "tag_compliance must count TASKS via a per-task CTE"

    for fn in (
        lambda: rmm.cost_by_feature("p", FROM_S, TO_S, FROM_DT, TO_DT),
        lambda: rmm.cost_trend_series("p", None, FROM_S, TO_S, FROM_DT, TO_DT),
    ):
        sink.clear()
        await fn()
        assert "ae.task_id" in sink[-1].lower(), "task-level series must group by task key"


@pytest.mark.asyncio
async def test_token_summary_counts_tasks_not_calls(monkeypatch):
    """token_summary.task_count must count distinct TASKS (via the ae.task_id key),
    not raw LLM calls — it only gates has_data, but must be consistent with the
    other task-level metrics. Token SUMs stay call-level (per-call facts)."""
    sink: list[str] = []
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: (lambda: _SqlCapSession(sink)))

    await rmm.token_summary("p", None, FROM_S, TO_S, FROM_DT, TO_DT)
    ts_sql = sink[-1].lower()
    assert "ae.task_id" in ts_sql and "count(distinct" in ts_sql, \
        "token_summary must count TASKS (distinct task key), not calls"
    # Token totals remain call-level SUMs.
    assert "sum(input_tokens)" in ts_sql and "sum(total_tokens)" in ts_sql

