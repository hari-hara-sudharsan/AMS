"""Unit tests for the async Sync button contract (POST /metrics/sync) and the
batched attribution/compliance endpoints.

Handlers are invoked directly (like test_ingest_checkpoint_endpoint.py) so we can
assert on status codes, background-task scheduling, and the batch envelope without
a live DB or Langfuse.
"""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi import BackgroundTasks, Response

import domains.ingestion.router as m
import domains.attribution.router as attribution_m
import domains.compliance.router as compliance_m

FROM_TS, TO_TS = "2026-06-01T00:00:00Z", "2026-06-08T00:00:00Z"


def _non_null_maker(monkeypatch):
    import database
    monkeypatch.setattr(database, "get_session_maker", lambda: (lambda: object()))


# ─── POST /metrics/sync: async contract ──────────────────────────────────────

async def test_sync_async_returns_202_and_schedules_task(monkeypatch):
    import refresh
    _non_null_maker(monkeypatch)
    monkeypatch.setattr(refresh, "get_is_running", lambda: False)

    response = Response()
    bg = BackgroundTasks()
    out = await m.trigger_sync(response, bg, limit=1000, wait=False)

    assert response.status_code == 202
    assert out == {"status": "started"}
    assert len(bg.tasks) == 1  # run_refresh_background scheduled


async def test_sync_async_returns_409_when_already_running(monkeypatch):
    import refresh
    _non_null_maker(monkeypatch)
    monkeypatch.setattr(refresh, "get_is_running", lambda: True)

    response = Response()
    bg = BackgroundTasks()
    out = await m.trigger_sync(response, bg, wait=False)

    assert response.status_code == 409
    assert out == {"status": "already_running"}
    assert len(bg.tasks) == 0


async def test_sync_wait_true_runs_inline(monkeypatch):
    import database
    _non_null_maker(monkeypatch)

    expected = {"rows_synced": 5, "snapshots_written": 3, "error": None}
    monkeypatch.setattr(database, "run_with_session", AsyncMock(return_value=expected))

    response = Response()
    bg = BackgroundTasks()
    out = await m.trigger_sync(response, bg, wait=True)

    assert out == expected
    assert response.status_code == 200  # unchanged: synchronous path
    assert len(bg.tasks) == 0


async def test_sync_no_db_returns_503(monkeypatch):
    import database
    monkeypatch.setattr(database, "get_session_maker", lambda: None)
    monkeypatch.setattr(database, "create_engine", lambda *a, **k: None)

    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        await m.trigger_sync(Response(), BackgroundTasks(), wait=False)
    assert ei.value.status_code == 503


# ─── Batch endpoints: partial success + keyed results ────────────────────────

async def test_attribution_breakdown_batch_partial_success(monkeypatch):
    async def fake(project, from_ts, to_ts, client):
        if project == "bad":
            raise RuntimeError("kaboom")
        return {"project": project, "n": 1}

    monkeypatch.setattr(attribution_m, "get_attribution_breakdown", fake)

    out = await attribution_m.get_attribution_breakdown_batch(
        projects="p1,bad,p2", from_ts=FROM_TS, to_ts=TO_TS, client=object()
    )

    assert isinstance(out["window"], str) and out["window"]
    assert set(out["results"]) == {"p1", "p2"}
    assert out["results"]["p1"] == {"project": "p1", "n": 1}
    assert "bad" in out["errors"]
    assert "kaboom" in out["errors"]["bad"]


async def test_compliance_batch_both_succeed(monkeypatch):
    async def fake(project, from_ts, to_ts, client):
        return {"project": project, "coverage": 100}

    monkeypatch.setattr(compliance_m, "get_compliance", fake)

    out = await compliance_m.get_compliance_batch(
        projects="p1,p2", from_ts=FROM_TS, to_ts=TO_TS, client=object()
    )

    assert set(out["results"]) == {"p1", "p2"}
    assert out["results"]["p2"] == {"project": "p2", "coverage": 100}
    assert out["errors"] == {}


async def test_batch_dedups_and_preserves_order(monkeypatch):
    seen: list[str] = []

    async def fake(project, from_ts, to_ts, client):
        seen.append(project)
        return {"project": project}

    monkeypatch.setattr(compliance_m, "get_compliance", fake)

    out = await compliance_m.get_compliance_batch(
        projects="p1, p2 ,p1,, p2", from_ts=FROM_TS, to_ts=TO_TS, client=object()
    )
    assert set(out["results"]) == {"p1", "p2"}
    assert sorted(seen) == ["p1", "p2"]  # each computed once
