from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

import domains.ingestion.router as m
import domains._shared as shared_m


class _DummySession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _fake_maker(monkeypatch):
    import database

    def maker():
        def _mk():
            return _DummySession()

        return _mk

    monkeypatch.setattr(database, "get_session_maker", maker)


async def test_get_ingest_checkpoint_returns_status(monkeypatch):
    import ingest_checkpoint

    status = {
        "scope": "global",
        "cutoff_ts": "2026-01-01T00:00:00+00:00",
        "table_cutoff_ts": "2026-01-01T00:00:00+00:00",
        "env_cutoff_ts": None,
        "in_future": False,
    }

    async def fake_status(session):
        return status

    monkeypatch.setattr(ingest_checkpoint, "checkpoint_status", fake_status)
    _fake_maker(monkeypatch)

    out = await shared_m.get_ingest_checkpoint()
    assert out == status


async def test_get_ingest_checkpoint_soft_fails(monkeypatch):
    import database

    monkeypatch.setattr(
        database,
        "get_session_maker",
        lambda: (_ for _ in ()).throw(RuntimeError("db boom")),
    )

    out = await shared_m.get_ingest_checkpoint()
    assert "error" in out
    assert "db boom" in out["error"]


async def test_post_ingest_checkpoint_no_body_sets_now(monkeypatch):
    import ingest_checkpoint

    seen: dict = {}

    async def fake_set(session, cutoff_ts, reason="manual"):
        seen["cutoff_ts"] = cutoff_ts
        seen["reason"] = reason
        return cutoff_ts

    async def fake_status(session):
        return {
            "scope": "global",
            "cutoff_ts": seen["cutoff_ts"].isoformat(),
            "table_cutoff_ts": seen["cutoff_ts"].isoformat(),
            "env_cutoff_ts": None,
            "in_future": False,
        }

    monkeypatch.setattr(ingest_checkpoint, "set_ingest_cutoff", fake_set)
    monkeypatch.setattr(ingest_checkpoint, "checkpoint_status", fake_status)
    _fake_maker(monkeypatch)

    before = datetime.now(timezone.utc)
    out = await m.set_ingest_checkpoint(body=None)
    after = datetime.now(timezone.utc)

    assert "cutoff_ts" in seen
    assert seen["reason"] == "manual"
    assert before <= seen["cutoff_ts"] <= after
    assert out["cutoff_ts"] == seen["cutoff_ts"].isoformat()


async def test_post_ingest_checkpoint_explicit_ts(monkeypatch):
    import ingest_checkpoint

    seen: dict = {}

    async def fake_set(session, cutoff_ts, reason="manual"):
        seen["cutoff_ts"] = cutoff_ts
        seen["reason"] = reason
        return cutoff_ts

    async def fake_status(session):
        return {"cutoff_ts": seen["cutoff_ts"].isoformat()}

    monkeypatch.setattr(ingest_checkpoint, "set_ingest_cutoff", fake_set)
    monkeypatch.setattr(ingest_checkpoint, "checkpoint_status", fake_status)
    _fake_maker(monkeypatch)

    await m.set_ingest_checkpoint(body={"cutoff_ts": "2025-06-01T12:00:00Z", "reason": "backfill"})

    assert seen["cutoff_ts"] == datetime(2025, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert seen["reason"] == "backfill"


async def test_post_ingest_checkpoint_future_raises_400(monkeypatch):
    import ingest_checkpoint

    async def fake_set(session, cutoff_ts, reason="manual"):
        raise ValueError("cutoff_ts is in the future; refusing")

    monkeypatch.setattr(ingest_checkpoint, "set_ingest_cutoff", fake_set)
    _fake_maker(monkeypatch)

    with pytest.raises(HTTPException) as ei:
        await m.set_ingest_checkpoint(body={"cutoff_ts": "2999-01-01T00:00:00Z"})
    assert ei.value.status_code == 400


# --- cache freshness: a set must be visible in-process immediately (no TTL) ---


class _CapResult:
    def __init__(self, row=None):
        self._row = row

    def first(self):
        return self._row

    def mappings(self):
        return self

    def one(self):
        return {}


class _StatefulCheckpointSession:
    """Models the INSERT ... ON CONFLICT + SELECT cutoff_ts round trip so the real
    set_ingest_cutoff / checkpoint_status code paths run end to end."""

    def __init__(self):
        self.stored = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, statement, params=None):
        sql = str(statement)
        if "INSERT INTO ingestion_checkpoint" in sql:
            self.stored = params["ts"]
            return _CapResult(None)
        if "SELECT cutoff_ts" in sql:
            return _CapResult((self.stored,) if self.stored is not None else None)
        return _CapResult(None)

    async def commit(self):
        pass

    async def rollback(self):
        pass


async def test_post_ingest_checkpoint_refreshes_cache_immediately(monkeypatch):
    """After the endpoint writes a new cutoff, the in-process cached getter must
    return it immediately — no 30s TTL lag that could serve pre-clear data."""
    import database
    import ingest_checkpoint

    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    ingest_checkpoint.invalidate_cache()
    assert ingest_checkpoint.get_cached_cutoff() is None

    session = _StatefulCheckpointSession()
    monkeypatch.setattr(database, "get_session_maker", lambda: (lambda: session))

    await m.set_ingest_checkpoint(body={"cutoff_ts": "2026-06-01T12:00:00Z"})

    cached = ingest_checkpoint.get_cached_cutoff()
    assert cached == datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
