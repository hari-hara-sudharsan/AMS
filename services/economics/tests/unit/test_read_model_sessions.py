"""Unit tests for read_model_sessions.py (task-level mirror metric paths).

Use a lightweight fake async session (no live Postgres). Verify the None-when-no-DB
contract, the zero-row EMPTY-response contract, and core aggregation (per-task
grouping, percentile parity via compute._compute_percentiles, breach flags).
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

import read_model_metrics as rmm
import read_model_sessions as rms

FROM_TS, TO_TS = "2026-06-01T00:00:00Z", "2026-06-08T00:00:00Z"
FROM_DT = datetime(2026, 6, 1, tzinfo=timezone.utc)
TO_DT = datetime(2026, 6, 8, tzinfo=timezone.utc)


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)


class _FakeSession:
    def __init__(self, result_sets):
        self._q = list(result_sets)
        self._i = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        rows = self._q[self._i] if self._i < len(self._q) else []
        self._i += 1
        return _FakeResult(rows)


def _maker(result_sets):
    def factory():
        return _FakeSession(result_sets)
    return factory


def _no_db(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: None)
    monkeypatch.setattr(rmm.database, "create_engine", lambda *a, **k: (None, None))


def _with_rows(monkeypatch, *result_sets):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(result_sets))


# --- None-when-no-DB contract ---------------------------------------------

@pytest.mark.asyncio
async def test_all_functions_return_none_without_db(monkeypatch):
    _no_db(monkeypatch)
    assert await rms.tail_risk("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rms.runaway_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rms.retry_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rms.agent_guardrail_coverage("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rms.per_task_costs("p", None, FROM_DT, TO_DT) is None
    assert await rms.cost_per_outcome_from_mirror(
        "p", None, FROM_TS, TO_TS, FROM_DT, TO_DT, {"t1"}, 0.7) is None


# --- Zero-row EMPTY-response contract --------------------------------------

@pytest.mark.asyncio
async def test_tail_risk_empty_window(monkeypatch):
    _with_rows(monkeypatch, [])
    r = await rms.tail_risk("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r is not None
    assert r.task_count == 0
    assert r.p50_cost_usd is None and r.p99_cost_usd is None
    assert r.tail_ratio is None and r.tail_alert is False
    assert r.guardrail_breach_count == 0


@pytest.mark.asyncio
async def test_runaway_and_retry_empty_window(monkeypatch):
    _with_rows(monkeypatch, [])
    r = await rms.runaway_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r is not None and r.sessions == [] and r.total_above_threshold == 0
    _with_rows(monkeypatch, [])
    r2 = await rms.retry_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r2 is not None and r2.sessions == [] and r2.total_retry_sessions == 0


@pytest.mark.asyncio
async def test_agent_coverage_empty_window(monkeypatch):
    _with_rows(monkeypatch, [])
    r = await rms.agent_guardrail_coverage("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r is not None and r.agents == [] and r.total_agents == 0 and r.coverage_pct == 0.0


@pytest.mark.asyncio
async def test_cost_per_outcome_empty_outcome_set_short_circuits(monkeypatch):
    # Empty outcome set => null cost_per_outcome + note, without a DB query.
    _with_rows(monkeypatch)  # no result sets queued; must not be consulted
    r = await rms.cost_per_outcome_from_mirror(
        "p", None, FROM_TS, TO_TS, FROM_DT, TO_DT, set(), 0.7)
    assert r is not None
    assert r.cost_per_outcome_usd is None
    assert r.successful_task_count == 0
    assert r.note == "no outcome scores in window"


# --- Aggregation correctness ----------------------------------------------

@pytest.mark.asyncio
async def test_tail_risk_percentiles_and_breach(monkeypatch):
    rows = [
        {"task_key": "a", "cost": Decimal("1.0"), "iterations": 1, "breached": False},
        {"task_key": "b", "cost": Decimal("2.0"), "iterations": 3, "breached": True},
        {"task_key": "c", "cost": Decimal("3.0"), "iterations": 2, "breached": False},
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.tail_risk("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r.task_count == 3
    assert r.max_cost_usd == 3.0
    assert r.guardrail_breach_count == 1
    assert r.guardrail_alert is True  # a breach exists
    assert r.p99_iterations is not None


@pytest.mark.asyncio
async def test_cost_per_outcome_sums_only_passing_tasks(monkeypatch):
    rows = [
        {"task_key": "a", "cost": Decimal("2.0"), "iterations": None},
        {"task_key": "b", "cost": Decimal("4.0"), "iterations": None},
        {"task_key": "c", "cost": Decimal("8.0"), "iterations": None},
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.cost_per_outcome_from_mirror(
        "p", None, FROM_TS, TO_TS, FROM_DT, TO_DT, {"a", "c"}, 0.7)
    assert r.successful_task_count == 2
    assert r.total_cost_usd_successful == 10.0
    assert r.cost_per_outcome_usd == 5.0


@pytest.mark.asyncio
async def test_runaway_filters_above_p95(monkeypatch):
    rows = [
        {"task_key": f"t{i}", "cost": Decimal(str(i)), "iterations": 1,
         "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False}
        for i in range(1, 11)
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.runaway_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT, limit=20)
    # Only the most expensive tasks exceed the P95 threshold.
    assert r.total_above_threshold >= 1
    assert all(s.cost_usd > (r.p95_threshold_usd or 0) for s in r.sessions)


# --- Agent retry loops (ae.retries) -----------------------------------------


@pytest.mark.asyncio
async def test_retry_sessions_filters_on_retries_with_legacy_fallback(monkeypatch):
    rows = [
        # New SDK, real retry loop: included.
        {"task_key": "loop", "cost": Decimal("2.0"), "iterations": 4, "retries": 3,
         "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False},
        # New SDK, multi-step reasoning WITHOUT failures: excluded (retries=0).
        {"task_key": "reason", "cost": Decimal("5.0"), "iterations": 6, "retries": 0,
         "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False},
        # Legacy trace (no ae.retries tag): falls back to iterations > 1 → included.
        {"task_key": "legacy", "cost": Decimal("1.0"), "iterations": 2, "retries": None,
         "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False},
        # Legacy single-call trace: excluded.
        {"task_key": "single", "cost": Decimal("9.0"), "iterations": 1, "retries": None,
         "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False},
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.retry_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    ids = {s.trace_id for s in r.sessions}
    assert ids == {"loop", "legacy"}
    assert r.total_retry_sessions == 2
    loop = next(s for s in r.sessions if s.trace_id == "loop")
    assert loop.retries == 3 and loop.iterations == 4


@pytest.mark.asyncio
async def test_retry_sessions_includes_repeat_loops_without_failures(monkeypatch):
    """A task with tool_repeats > 0 but retries = 0 (stuck loop, no explicit
    errors) is included; a clean task with neither is excluded."""
    rows = [
        {"task_key": "stuck", "cost": Decimal("1.5"), "iterations": 3, "retries": 0,
         "tool_repeats": 4, "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False},
        {"task_key": "clean", "cost": Decimal("1.0"), "iterations": 3, "retries": 0,
         "tool_repeats": None, "feature": "f", "agent_name": "ag", "ts": FROM_DT, "breached": False},
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.retry_sessions("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    ids = {s.trace_id for s in r.sessions}
    assert ids == {"stuck"}
    assert r.sessions[0].tool_repeats == 4


@pytest.mark.asyncio
async def test_tail_risk_p99_retries(monkeypatch):
    rows = [
        {"task_key": "a", "cost": Decimal("1.0"), "iterations": 1, "retries": 0, "breached": False},
        {"task_key": "b", "cost": Decimal("2.0"), "iterations": 4, "retries": 3, "breached": False},
        {"task_key": "c", "cost": Decimal("2.0"), "iterations": 5, "retries": 4, "breached": False},
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.tail_risk("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r.p99_retries is not None
    assert r.p99_retries >= 3


@pytest.mark.asyncio
async def test_tail_risk_p99_retries_none_for_legacy_rows(monkeypatch):
    rows = [
        {"task_key": "a", "cost": Decimal("1.0"), "iterations": 2, "breached": False},
    ]
    _with_rows(monkeypatch, rows)
    r = await rms.tail_risk("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r.p99_retries is None


# --- Multi-tenancy: scores read must be project-scoped ----------------------


class _SqlCapSession:
    """Captures the SQL text of each execute() so tests can assert on it."""

    def __init__(self, sink, rows=None):
        self.sink = sink
        self._rows = rows or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        self.sink.append(str(statement))
        return _FakeResult(self._rows)


@pytest.mark.asyncio
async def test_breach_scores_read_is_project_scoped(monkeypatch):
    """The guardrail_breach join into the cross-project langfuse_scores mirror must
    filter by project_key so one tenant's breach can't bleed into another's tail
    risk (langfuse_scores is GLOBAL; a bare trace_id join is not tenant-safe)."""
    sink: list[str] = []
    monkeypatch.setattr(
        rmm.database, "get_session_maker", lambda: (lambda: _SqlCapSession(sink))
    )
    # tail_risk / runaway_sessions / retry_sessions all build the breach join.
    await rms.tail_risk("proj-a", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    sql = sink[-1].lower()
    assert "langfuse_scores" in sql
    assert "project_key = :project" in sql, "breach scores read must be project-scoped"


# --- cost_per_session (network-run grouping) --------------------------------

class _FakeOneResult:
    """Fake for the single-row aggregate SELECT (mappings().one())."""

    def __init__(self, row):
        self._row = row

    def mappings(self):
        return self

    def one(self):
        return self._row


class _FakeOneSession:
    def __init__(self, row):
        self._row = row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        return _FakeOneResult(self._row)


def _with_session_row(monkeypatch, row):
    monkeypatch.setattr(
        rmm.database, "get_session_maker", lambda: (lambda: _FakeOneSession(row))
    )


@pytest.mark.asyncio
async def test_cost_per_session_returns_none_without_db(monkeypatch):
    _no_db(monkeypatch)
    assert await rms.cost_per_session("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT) is None


@pytest.mark.asyncio
async def test_cost_per_session_empty_window(monkeypatch):
    _with_session_row(monkeypatch, {"session_count": 0, "total_cost": 0, "task_count": 0})
    r = await rms.cost_per_session("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r is not None
    assert r.session_count == 0 and r.task_count == 0
    assert r.cost_per_session_usd is None
    assert r.avg_tasks_per_session is None
    assert r.total_cost_usd == 0.0


@pytest.mark.asyncio
async def test_cost_per_session_aggregates_network_runs(monkeypatch):
    # 2 network runs, 5 agent-tasks total, $6.00 spend => $3.00/session, 2.5 tasks/session
    _with_session_row(
        monkeypatch,
        {"session_count": 2, "total_cost": Decimal("6.0"), "task_count": 5},
    )
    r = await rms.cost_per_session("p", "claims-workflow", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r is not None
    assert r.session_count == 2 and r.task_count == 5
    assert r.cost_per_session_usd == pytest.approx(3.0)
    assert r.avg_tasks_per_session == pytest.approx(2.5)
    assert r.feature == "claims-workflow"
    assert r.truncated is False


def test_session_key_sql_shape():
    """The session key must prefer ae.session_id, then the native column, then
    degrade to the task key. Guards the contract with migration 0021 (index
    expression must stay byte-equivalent) and ensures sessions are counted,
    never raw calls."""
    assert "ae.session_id" in rms._SESSION_KEY
    assert "NULLIF(session_id,'')" in rms._SESSION_KEY
    assert rms._SESSION_KEY.endswith(
        "NULLIF(request_tags->>'ae.task_id',''), "
        "NULLIF(task_id,''), source_request_id)"
    )
