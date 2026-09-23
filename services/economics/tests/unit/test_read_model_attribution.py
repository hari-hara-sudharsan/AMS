"""Unit tests for read_model_attribution.py (attribution mirror metric paths).

Fake async session (no live Postgres). Verify the None-when-no-DB contract, the
zero-row EMPTY-response contract, and that the shim approach reproduces the
compute_attribution aggregation (fully-attributed detection, chargeback status).
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

import read_model_metrics as rmm
import read_model_attribution as rma

FROM_TS, TO_TS = "2026-06-01T00:00:00Z", "2026-06-30T00:00:00Z"
FROM_DT = datetime(2026, 6, 1, tzinfo=timezone.utc)
TO_DT = datetime(2026, 6, 30, tzinfo=timezone.utc)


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


def _task(task_key, cost, tokens=100, team="teamA", feature="feat",
          environment="prod", agent_name="agent", usecase="uc",
          user_segment="seg", ts=FROM_DT, project_key="p"):
    return {
        "task_key": task_key, "cost": Decimal(str(cost)), "tokens": tokens, "ts": ts,
        "team": team, "feature": feature, "environment": environment,
        "agent_name": agent_name, "usecase": usecase, "user_segment": user_segment,
        "project_key": project_key,
    }


@pytest.mark.asyncio
async def test_all_functions_return_none_without_db(monkeypatch):
    _no_db(monkeypatch)
    assert await rma.attribution_breakdown("p", FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rma.chargeback("p", FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rma.attribution_trend("p", FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rma.compliance("p", FROM_TS, TO_TS, FROM_DT, TO_DT) is None
    assert await rma.agent_gate("p", FROM_TS, TO_TS, FROM_DT, TO_DT) is None


@pytest.mark.asyncio
async def test_empty_window_shapes(monkeypatch):
    # attribution_breakdown + compliance each run 2 queries (current + prev).
    _with_rows(monkeypatch, [], [])
    b = await rma.attribution_breakdown("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert b is not None and b.total_task_count == 0 and b.total_cost_usd == 0.0
    assert set(b.dimensions.keys()) == set(rma.ca.DIMENSIONS.keys())

    _with_rows(monkeypatch, [])
    c = await rma.chargeback("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert c is not None and c.total_spend_usd == 0.0 and c.ledger == []

    _with_rows(monkeypatch, [])
    t = await rma.attribution_trend("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert t is not None and t.months == []

    _with_rows(monkeypatch, [], [])
    comp = await rma.compliance("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert comp is not None and comp.total_task_count == 0
    assert len(comp.dimensions) == len(rma.ca.COMPLIANCE_DIMENSIONS)

    _with_rows(monkeypatch, [])
    g = await rma.agent_gate("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert g is not None and g.agents == [] and g.total == 0


@pytest.mark.asyncio
async def test_chargeback_fully_attributed(monkeypatch):
    rows = [_task("a", "3.0"), _task("b", "1.0")]
    _with_rows(monkeypatch, rows)
    c = await rma.chargeback("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert c.total_spend_usd == 4.0
    assert c.attributed_spend_usd == 4.0      # both carry all 5 core tags
    assert c.attributed_pct == 100.0
    assert c.teams_total == 1
    assert c.teams_chargeback_ready == 1      # 100% attribution -> "ready"
    assert c.unattributable == []


@pytest.mark.asyncio
async def test_chargeback_preserves_sub_cent_cost_per_task(monkeypatch):
    _with_rows(monkeypatch, [_task("a", "0.000001")])

    chargeback = await rma.chargeback("p", FROM_TS, TO_TS, FROM_DT, TO_DT)

    assert chargeback.ledger[0].cost_usd == 0.000001
    assert chargeback.ledger[0].cost_per_task == 0.000001


@pytest.mark.asyncio
async def test_chargeback_partial_attribution_untagged(monkeypatch):
    # A task missing agent_name is NOT fully attributed -> unattributable ledger.
    rows = [_task("a", "3.0"), _task("b", "1.0", agent_name="")]
    _with_rows(monkeypatch, rows)
    c = await rma.chargeback("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert c.total_spend_usd == 4.0
    assert c.attributed_spend_usd == 3.0
    assert c.unattributed_spend_usd == 1.0
    assert len(c.unattributable) == 1


@pytest.mark.asyncio
async def test_breakdown_dimensions_aggregate(monkeypatch):
    rows = [_task("a", "2.0", team="teamA"), _task("b", "6.0", team="teamB")]
    _with_rows(monkeypatch, rows, [])  # current, prev(empty)
    b = await rma.attribution_breakdown("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert b.total_task_count == 2
    assert b.total_cost_usd == 8.0
    team_rows = {r.tag_value: r for r in b.dimensions["team"]}
    assert team_rows["teamB"].spend_usd == 6.0
    assert team_rows["teamB"].pct_of_total == 75.0


@pytest.mark.asyncio
async def test_agent_gate_compliant(monkeypatch):
    rows = [_task("a", "1.0", agent_name="agentX")]
    _with_rows(monkeypatch, rows)
    g = await rma.agent_gate("p", FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert g.total == 1
    assert g.agents[0].agent_name == "agentX"
    assert g.agents[0].compliant is True
    assert g.agents[0].missing_tags == []
    assert g.non_compliant == 0
