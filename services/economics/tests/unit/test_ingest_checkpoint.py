"""Unit tests for ingest_checkpoint (ingestion consistency floor)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import ingest_checkpoint as ic


class _Result:
    def __init__(self, row=None):
        self._row = row

    def first(self):
        return self._row


class _Session:
    """Fake async session: SELECT returns a scripted row; can raise (missing table)."""

    def __init__(self, row=None, raise_exc=None):
        self._row = row
        self._raise = raise_exc
        self.commits = 0
        self.rollbacks = 0
        self.executed = []

    async def execute(self, stmt, params=None):
        self.executed.append((str(stmt), params))
        if self._raise is not None:
            raise self._raise
        return _Result(self._row)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    ic._invalidate_cache()
    monkeypatch.delenv(ic._ENV_CUTOFF, raising=False)
    yield
    ic._invalidate_cache()


# --- get_ingest_cutoff -----------------------------------------------------


async def test_no_cutoff_returns_none():
    s = _Session(row=None)
    assert await ic.get_ingest_cutoff(s, use_cache=False) is None


async def test_table_cutoff_returned():
    ts = NOW - timedelta(days=3)
    s = _Session(row=(ts,))
    got = await ic.get_ingest_cutoff(s, use_cache=False)
    assert got == ts


async def test_env_cutoff_returned(monkeypatch):
    ts = NOW - timedelta(days=5)
    monkeypatch.setenv(ic._ENV_CUTOFF, ts.isoformat())
    s = _Session(row=None)
    got = await ic.get_ingest_cutoff(s, use_cache=False)
    assert abs((got - ts).total_seconds()) < 1


async def test_max_of_table_and_env(monkeypatch):
    older = NOW - timedelta(days=10)
    newer = NOW - timedelta(days=2)
    # table older, env newer -> env wins (max)
    monkeypatch.setenv(ic._ENV_CUTOFF, newer.isoformat())
    s = _Session(row=(older,))
    got = await ic.get_ingest_cutoff(s, use_cache=False)
    assert abs((got - newer).total_seconds()) < 1
    # table newer, env older -> table wins
    ic._invalidate_cache()
    monkeypatch.setenv(ic._ENV_CUTOFF, older.isoformat())
    s2 = _Session(row=(newer,))
    got2 = await ic.get_ingest_cutoff(s2, use_cache=False)
    assert got2 == newer


async def test_fail_open_on_missing_table():
    s = _Session(raise_exc=RuntimeError("relation \"ingestion_checkpoint\" does not exist"))
    assert await ic.get_ingest_cutoff(s, use_cache=False) is None
    assert s.rollbacks == 1  # rolled back the failed read


async def test_naive_row_is_treated_as_utc():
    naive = (NOW - timedelta(days=1)).replace(tzinfo=None)
    s = _Session(row=(naive,))
    got = await ic.get_ingest_cutoff(s, use_cache=False)
    assert got.tzinfo is not None
    assert got == naive.replace(tzinfo=timezone.utc)


# --- TTL cache -------------------------------------------------------------


async def test_ttl_cache_avoids_reread():
    ts1 = NOW - timedelta(days=1)
    s = _Session(row=(ts1,))
    first = await ic.get_ingest_cutoff(s)          # populates cache
    assert first == ts1
    # a different session with a newer value must NOT be seen while cached
    s2 = _Session(row=(NOW - timedelta(hours=1),))
    cached = await ic.get_ingest_cutoff(s2, use_cache=True)
    assert cached == ts1                            # served from cache
    assert s2.executed == []                        # never queried
    fresh = await ic.get_ingest_cutoff(s2, use_cache=False)
    assert fresh == NOW - timedelta(hours=1)        # bypass cache -> new value


# --- set_ingest_cutoff -----------------------------------------------------


async def test_set_upserts_and_commits():
    s = _Session(row=None)
    ts = NOW - timedelta(hours=2)
    got = await ic.set_ingest_cutoff(s, ts, reason="test")
    assert got == ts
    assert s.commits == 1
    assert any("INSERT INTO ingestion_checkpoint" in q for q, _ in s.executed)


async def test_set_rejects_future_cutoff():
    s = _Session(row=None)
    with pytest.raises(ValueError):
        await ic.set_ingest_cutoff(s, NOW + timedelta(days=1))
    assert s.commits == 0


async def test_set_accepts_naive_datetime():
    s = _Session(row=None)
    got = await ic.set_ingest_cutoff(s, (NOW - timedelta(hours=1)).replace(tzinfo=None))
    assert got.tzinfo is not None
    assert s.commits == 1


# --- to_naive_utc + status -------------------------------------------------


def test_to_naive_utc():
    aware = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert ic.to_naive_utc(aware) == datetime(2026, 1, 2, 3, 4, 5)
    naive = datetime(2026, 1, 2, 3, 4, 5)
    assert ic.to_naive_utc(naive) == naive


async def test_checkpoint_status(monkeypatch):
    table_ts = NOW - timedelta(days=2)
    env_ts = NOW - timedelta(days=9)
    monkeypatch.setenv(ic._ENV_CUTOFF, env_ts.isoformat())
    s = _Session(row=(table_ts,))
    st = await ic.checkpoint_status(s)
    assert st["scope"] == "global"
    assert st["table_cutoff_ts"] == table_ts.isoformat()
    assert st["cutoff_ts"] == table_ts.isoformat()   # max(table, env) = table (newer)
    assert st["in_future"] is False
