"""Unit tests for mirror_retention (bounded rolling-window eviction + gauge).

Uses lightweight fake async sessions (no live Postgres), mirroring the
``_FakeSession`` style of test_scores_cache.py. Covers: disabled no-op, batched
drain, per-run cap, partial batch, error rollback, retention floor, and the
mirror_stats gauge.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import mirror_retention as mr


# --- Fakes -----------------------------------------------------------------


class _Result:
    def __init__(self, rowcount=0, mapping=None, scalar=None):
        self.rowcount = rowcount
        self._mapping = mapping
        self._scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self._mapping

    def scalar(self):
        return self._scalar


class _EvictSession:
    """Scripts a sequence of DELETE rowcounts; tracks commit/rollback/execute."""

    def __init__(self, rowcounts, raise_on=None):
        self._rc = list(rowcounts)
        self.commits = 0
        self.rollbacks = 0
        self.executes = 0
        self._raise_on = raise_on  # 1-based execute index to raise on

    async def execute(self, stmt, params=None):
        self.executes += 1
        if self._raise_on is not None and self.executes == self._raise_on:
            raise RuntimeError("boom")
        rc = self._rc.pop(0) if self._rc else 0
        return _Result(rowcount=rc)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


class _StatsSession:
    """Returns a stats mapping on the 1st execute then a scalar est on the 2nd."""

    def __init__(self, rows, oldest, newest, est, raise_exc=None):
        self._mapping = {"rows": rows, "oldest": oldest, "newest": newest}
        self._est = est
        self._raise = raise_exc
        self._calls = 0

    async def execute(self, stmt, params=None):
        self._calls += 1
        if self._raise is not None:
            raise self._raise
        if self._calls == 1:
            return _Result(mapping=self._mapping)
        return _Result(scalar=self._est)


NOW = datetime.now(timezone.utc)


@pytest.fixture
def _on(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED", "true")


# --- enabled()/retention_days() config -------------------------------------


@pytest.mark.parametrize("val,expected", [("true", True), ("1", True), ("Yes", True),
                                          ("", False), ("0", False), ("false", False)])
def test_eviction_enabled(monkeypatch, val, expected):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED", val)
    assert mr.eviction_enabled() is expected


def test_retention_days_default(monkeypatch):
    monkeypatch.delenv("ECONOMICS_SCORES_MIRROR_RETENTION_DAYS", raising=False)
    assert mr.retention_days() == 120


def test_retention_days_floored_to_90(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_RETENTION_DAYS", "10")
    assert mr.retention_days() == 90  # never below the max dashboard window


def test_retention_days_honours_larger(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_RETENTION_DAYS", "200")
    assert mr.retention_days() == 200


def test_retention_days_bogus_falls_back(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_RETENTION_DAYS", "notanumber")
    assert mr.retention_days() == 120


# --- evict_once ------------------------------------------------------------


async def test_evict_disabled_is_noop(monkeypatch):
    monkeypatch.delenv("ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED", raising=False)
    s = _EvictSession([9999])
    result = await mr.evict_once(s)
    assert result == {"enabled": False, "deleted": 0, "batches": 0, "capped": False}
    assert s.executes == 0  # never touched the DB


async def test_evict_drains_in_batches(_on, monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICT_BATCH", "5000")
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICT_MAX_PER_RUN", "50000")
    s = _EvictSession([5000, 1200])  # 2nd batch short => drained
    result = await mr.evict_once(s)
    assert result["enabled"] is True
    assert result["deleted"] == 6200
    assert result["batches"] == 2
    assert result["capped"] is False
    assert s.commits == 2


async def test_evict_respects_per_run_cap(_on, monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICT_BATCH", "5000")
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICT_MAX_PER_RUN", "10000")
    s = _EvictSession([5000, 5000, 5000])  # more available, but cap stops at 10000
    result = await mr.evict_once(s)
    assert result["deleted"] == 10000
    assert result["batches"] == 2
    assert result["capped"] is True   # signals "more may remain for next cycle"
    assert s.executes == 2            # did not run a 3rd batch


async def test_evict_single_partial_batch(_on):
    s = _EvictSession([200])
    result = await mr.evict_once(s)
    assert result["deleted"] == 200
    assert result["batches"] == 1
    assert result["capped"] is False


async def test_evict_error_rolls_back_and_returns_partial(_on, monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICT_BATCH", "5000")
    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICT_MAX_PER_RUN", "50000")
    s = _EvictSession([5000], raise_on=2)  # 1st batch ok, 2nd raises
    result = await mr.evict_once(s)
    assert "error" in result
    assert result["deleted"] == 5000  # progress from the committed 1st batch
    assert s.rollbacks == 1


# --- mirror_stats gauge ----------------------------------------------------


async def test_mirror_stats_reports_gauge(_on):
    oldest = NOW - timedelta(days=100)
    newest = NOW - timedelta(hours=1)
    s = _StatsSession(rows=1000, oldest=oldest, newest=newest, est=3000)
    out = await mr.mirror_stats(s)
    assert out["rows"] == 1000
    assert out["oldest_ts"] == oldest.isoformat()
    assert out["newest_ts"] == newest.isoformat()
    assert 99.0 < out["span_days"] < 101.0
    assert out["est_traces_per_month"] == 3000.0
    assert out["pct_to_clickhouse_trigger"] == 3.0
    assert out["clickhouse_trigger_per_month"] == 100_000
    assert out["eviction_enabled"] is True
    assert out["retention_days"] == 120


async def test_mirror_stats_error_is_soft(_on):
    s = _StatsSession(0, None, None, 0, raise_exc=RuntimeError("db down"))
    out = await mr.mirror_stats(s)
    assert "error" in out
    # static keys still present even on failure
    assert out["retention_days"] == 120
    assert out["clickhouse_trigger_per_month"] == 100_000
