"""Unit tests for the in-process Scores Working Set (SWS) cache.

Covers the atomic-swap build, the None-means-fall-back-to-PG serve contract, and
— critically — timestamp-window correctness across a sync boundary. Uses a
lightweight fake async session (no live Postgres), mirroring the ``_FakeSession``
style of ``test_scores_read_model.py``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import scores_cache as sc


# --- Fakes -----------------------------------------------------------------


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)


class _FakeSession:
    """Async session whose execute() returns fake mirror rows (or raises)."""

    def __init__(self, rows, raise_exc=None):
        self._rows = rows
        self._raise = raise_exc
        self.calls: list[dict] = []

    async def execute(self, statement, params=None):
        self.calls.append({"statement": str(statement), "params": params})
        if self._raise is not None:
            raise self._raise
        return _FakeResult(self._rows)


def _row(name, trace_id, value, ts):
    return {"name": name, "trace_id": trace_id, "value": value, "ts": ts}


NOW = datetime.now(timezone.utc)


def _epoch(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).timestamp()


# --- Fixtures --------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset():
    sc.clear()
    yield
    sc.clear()


@pytest.fixture
def _on(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_CACHE", "true")


# --- 1. enabled() reflects env --------------------------------------------


def test_enabled_default_off(monkeypatch):
    monkeypatch.delenv("ECONOMICS_SCORES_CACHE", raising=False)
    assert sc.enabled() is False


@pytest.mark.parametrize("val", ["true", "TRUE", "1", "yes", "  Yes "])
def test_enabled_truthy(monkeypatch, val):
    monkeypatch.setenv("ECONOMICS_SCORES_CACHE", val)
    assert sc.enabled() is True


@pytest.mark.parametrize("val", ["", "0", "false", "no", "bogus"])
def test_enabled_falsey(monkeypatch, val):
    monkeypatch.setenv("ECONOMICS_SCORES_CACHE", val)
    assert sc.enabled() is False


# --- 2. Disabled => no-op build, serve returns None ------------------------


async def test_disabled_rebuild_noop_and_serve_none(monkeypatch):
    monkeypatch.delenv("ECONOMICS_SCORES_CACHE", raising=False)
    session = _FakeSession([_row("outcome", "t1", 0.9, _epoch(1))])
    result = await sc.rebuild_from_mirror(session)
    assert result == {"enabled": False}
    assert session.calls == []  # no work performed
    assert sc._SWS is None
    assert sc.outcome_scores(NOW - timedelta(days=1), NOW) is None
    assert sc.guardrail_breaches(NOW - timedelta(days=1), NOW) is None


# --- 3. Enabled + built: outcome map, threshold, guardrail set -------------


async def test_built_outcome_threshold_and_guardrail(_on):
    rows = [
        _row("outcome", "t1", 0.9, _epoch(3)),
        _row("outcome", "t2", 0.75, _epoch(2)),
        _row("outcome", "t3", 0.5, _epoch(1)),          # below threshold
        _row("outcome", "t4", None, _epoch(1)),          # value None -> skipped
        _row("guardrail_breach", "g1", None, _epoch(3)),
        _row("guardrail_breach", "g2", None, _epoch(2)),
    ]
    session = _FakeSession(rows)
    stats = await sc.rebuild_from_mirror(session, generation="2026-07-02T00:00:00+00:00")
    assert stats["enabled"] is True
    assert stats["outcome_n"] == 3  # t1, t2, t3 (t4 skipped for None value)
    assert stats["guardrail_n"] == 2

    frm = NOW - timedelta(days=1)
    out = sc.outcome_scores(frm, NOW, threshold=0.7)
    assert out == {"t1": 0.9, "t2": 0.75}  # t3 excluded in-memory by threshold
    assert all(isinstance(v, float) for v in out.values())

    breaches = sc.guardrail_breaches(frm, NOW)
    assert breaches == {"g1", "g2"}
    assert isinstance(breaches, set)


async def test_threshold_applied_in_memory_not_at_build(_on):
    # t3 at 0.5 is retained in the working set; threshold filtering is per-query.
    rows = [
        _row("outcome", "t1", 0.9, _epoch(2)),
        _row("outcome", "t3", 0.5, _epoch(1)),
    ]
    await sc.rebuild_from_mirror(_FakeSession(rows))
    frm = NOW - timedelta(days=1)
    assert sc.outcome_scores(frm, NOW, threshold=0.7) == {"t1": 0.9}
    assert sc.outcome_scores(frm, NOW, threshold=0.4) == {"t1": 0.9, "t3": 0.5}


# --- 4. Window filter correctness across a sync boundary (KEY test) --------


async def test_window_filter_by_score_timestamp(_on):
    # Rows span -26h .. -1h. A [-24h, now) query must EXCLUDE -26h/-25h and
    # INCLUDE the -2h row — filtering by the score TIMESTAMP, not build time.
    rows = [
        _row("outcome", "old26", 0.9, _epoch(26)),
        _row("outcome", "old25", 0.9, _epoch(25)),
        _row("outcome", "in2", 0.9, _epoch(2)),
        _row("outcome", "in1", 0.9, _epoch(1)),
        _row("guardrail_breach", "gold26", None, _epoch(26)),
        _row("guardrail_breach", "gin2", None, _epoch(2)),
    ]
    await sc.rebuild_from_mirror(_FakeSession(rows))

    frm = NOW - timedelta(hours=24)
    out = sc.outcome_scores(frm, NOW)
    assert out == {"in2": 0.9, "in1": 0.9}
    assert "old26" not in out and "old25" not in out

    breaches = sc.guardrail_breaches(frm, NOW)
    assert breaches == {"gin2"}
    assert "gold26" not in breaches


async def test_window_half_open_upper_bound(_on):
    rows = [
        _row("outcome", "before", 0.9, _epoch(3)),
        _row("outcome", "at", 0.9, _epoch(2)),
    ]
    await sc.rebuild_from_mirror(_FakeSession(rows))
    # Upper bound = timestamp of "at": half-open [.., to) excludes "at".
    to_dt = datetime.fromtimestamp(_epoch(2), tz=timezone.utc)
    frm = NOW - timedelta(days=1)
    assert sc.outcome_scores(frm, to_dt) == {"before": 0.9}


# --- 5. Zero-row window => {} / set() (built & fresh) ----------------------


async def test_zero_row_window_is_empty_not_none(_on):
    rows = [_row("outcome", "t1", 0.9, _epoch(2))]
    await sc.rebuild_from_mirror(_FakeSession(rows))
    # Window in the far past: no rows match, but cache is built & fresh => {}.
    frm = NOW - timedelta(days=10)
    to_dt = NOW - timedelta(days=9)
    assert sc.outcome_scores(frm, to_dt) == {}
    assert sc.guardrail_breaches(frm, to_dt) == set()


# --- 6. Stale working set => serve returns None ----------------------------


async def test_stale_working_set_serves_none(_on, monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_FRESH_TTL_SECONDS", "10")
    rows = [_row("outcome", "t1", 0.9, _epoch(2))]
    await sc.rebuild_from_mirror(_FakeSession(rows))
    assert sc.is_ready() is True

    # Force built_at into the past beyond the TTL.
    sc._SWS["built_at"] = NOW - timedelta(hours=1)
    assert sc.is_ready() is False
    frm = NOW - timedelta(days=1)
    assert sc.outcome_scores(frm, NOW) is None
    assert sc.guardrail_breaches(frm, NOW) is None


# --- 7. Overflow => refuses to build; preserves any prior cache ------------


async def test_overflow_refuses_to_build(_on, monkeypatch):
    """With no prior cache, an overflowing rebuild leaves _SWS None (serve => PG)."""
    monkeypatch.setenv("ECONOMICS_SCORES_CACHE_MAX_ROWS", "1")
    rows = [
        _row("outcome", "t1", 0.9, _epoch(2)),
        _row("outcome", "t2", 0.8, _epoch(1)),
    ]
    result = await sc.rebuild_from_mirror(_FakeSession(rows))
    assert result == {"enabled": True, "overflow": True, "rows": 2}
    assert sc._SWS is None
    frm = NOW - timedelta(days=1)
    assert sc.outcome_scores(frm, NOW) is None
    assert sc.guardrail_breaches(frm, NOW) is None


async def test_overflow_keeps_previous_good_cache(_on, monkeypatch):
    """A transient spike over the ceiling must NOT evict a working cache."""
    await sc.rebuild_from_mirror(_FakeSession([_row("outcome", "t1", 0.9, _epoch(2))]))
    frm = NOW - timedelta(days=1)
    assert sc.outcome_scores(frm, NOW) == {"t1": 0.9}
    snapshot = sc._SWS

    monkeypatch.setenv("ECONOMICS_SCORES_CACHE_MAX_ROWS", "1")
    big = [
        _row("outcome", "t2", 0.8, _epoch(2)),
        _row("outcome", "t3", 0.7, _epoch(1)),
    ]
    result = await sc.rebuild_from_mirror(_FakeSession(big))
    assert result["overflow"] is True
    assert sc._SWS is snapshot                          # not evicted
    assert sc.outcome_scores(frm, NOW) == {"t1": 0.9}   # still serving prior generation


async def test_build_precomputes_sorted_keys(_on):
    """Serve must use precomputed sorted keys parallel to the sorted data."""
    rows = [
        _row("outcome", "t1", 0.9, _epoch(3)),
        _row("outcome", "t2", 0.8, _epoch(1)),
        _row("guardrail_breach", "g1", None, _epoch(2)),
    ]
    await sc.rebuild_from_mirror(_FakeSession(rows))
    sws = sc._SWS
    assert sws["outcome_keys"] == [row[0] for row in sws["outcome"]]
    assert sws["outcome_keys"] == sorted(sws["outcome_keys"])
    assert sws["guardrail_keys"] == [row[0] for row in sws["guardrail"]]


# --- 8. Rebuild error leaves previous good _SWS intact ---------------------


async def test_rebuild_error_keeps_previous_cache(_on):
    good_rows = [_row("outcome", "t1", 0.9, _epoch(2))]
    await sc.rebuild_from_mirror(_FakeSession(good_rows))
    frm = NOW - timedelta(days=1)
    assert sc.outcome_scores(frm, NOW) == {"t1": 0.9}
    snapshot = sc._SWS

    # A failing rebuild must NOT null the good cache.
    failing = _FakeSession([], raise_exc=RuntimeError("boom"))
    result = await sc.rebuild_from_mirror(failing)
    assert "error" in result
    assert sc._SWS is snapshot  # unchanged
    assert sc.outcome_scores(frm, NOW) == {"t1": 0.9}


# --- extras: introspection / counters -------------------------------------


async def test_stats_and_counters(_on):
    rows = [
        _row("outcome", "t1", 0.9, _epoch(2)),
        _row("guardrail_breach", "g1", None, _epoch(2)),
    ]
    await sc.rebuild_from_mirror(_FakeSession(rows), generation="gen-1")
    frm = NOW - timedelta(days=1)
    sc.outcome_scores(frm, NOW)          # hit
    st = sc.stats()
    assert st["enabled"] is True
    assert st["ready"] is True
    assert st["rows"] == 2
    assert st["outcome_n"] == 1
    assert st["guardrail_n"] == 1
    assert st["generation"] == "gen-1"
    assert st["builds"] == 1
    assert st["hits"] >= 1
    assert st["horizon_days"] == 90
    assert st["built_at"] is not None


def test_clear_resets_state(_on):
    sc._SWS = {"outcome": [], "guardrail": [], "built_at": NOW, "generation": None, "rows": 0}
    sc._COUNTERS["hits"] = 5
    sc.clear()
    assert sc._SWS is None
    assert sc._COUNTERS["hits"] == 0
