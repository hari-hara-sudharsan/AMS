"""Unit tests for read_model_usage.py (model-usage + trend mirror paths)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

import read_model_metrics as rmm
import read_model_usage as rmu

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

    def one(self):
        return self._rows[0]

    def first(self):
        return self._rows[0] if self._rows else None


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


@pytest.mark.asyncio
async def test_none_without_db(monkeypatch):
    _no_db(monkeypatch)
    assert await rmu.model_usage("p", FROM_DT, TO_DT, "day") is None
    assert await rmu.trend("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT) is None


@pytest.mark.asyncio
async def test_model_usage_reads_snapshot_series(monkeypatch):
    series = {
        "granularity": "day",
        "buckets": ["2026-06-01"],
        "models": [
            {"model": "gpt-5.6-terra", "cost": 1.5, "tokens": 300, "calls": 3,
             "latencyP95": 200.0, "series": [{"ts": "2026-06-01", "cost": 1.5, "tokens": 300, "calls": 3, "latencyP95": 200.0}]},
            {"model": "gpt-5.6-luna", "cost": 0.5, "tokens": 100, "calls": 2,
             "latencyP95": 100.0, "series": [{"ts": "2026-06-01", "cost": 0.5, "tokens": 100, "calls": 2, "latencyP95": 100.0}]},
        ],
        "totals": {"cost": 2.0, "tokens": 400, "calls": 5, "latencyP95": 180.0},
    }
    snapshot_row = [{"payload": {"model_usage_series": series}}]
    _with_rows(monkeypatch, snapshot_row)
    r = await rmu.model_usage("p", FROM_DT, TO_DT, "day", window_label="7d")
    assert r == series


@pytest.mark.asyncio
async def test_model_usage_no_snapshot_returns_empty(monkeypatch):
    _with_rows(monkeypatch, [])  # no matching snapshot row
    r = await rmu.model_usage("p", FROM_DT, TO_DT, "day", window_label="7d")
    assert r == {
        "granularity": "day", "buckets": [], "models": [],
        "totals": {"cost": 0.0, "tokens": 0, "calls": 0, "latencyP95": 0.0},
    }


@pytest.mark.asyncio
async def test_trend_insufficient_data_when_empty(monkeypatch):
    empty = {"cost": Decimal("0"), "tokens": 0, "n": 0}
    _with_rows(monkeypatch, [empty], [empty])
    r = await rmu.trend("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    assert r is not None
    assert r.classification == "INSUFFICIENT_DATA"


@pytest.mark.asyncio
async def test_trend_decay(monkeypatch):
    cur = {"cost": Decimal("100"), "tokens": 1000, "n": 10}
    prev = {"cost": Decimal("50"), "tokens": 900, "n": 9}
    _with_rows(monkeypatch, [cur], [prev])
    r = await rmu.trend("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    # cost grew 100% vs usage ~11% => DECAY
    assert r.classification == "DECAY"
    assert r.cost_growth_pct == pytest.approx(100.0)


@pytest.mark.asyncio
async def test_trend_healthy(monkeypatch):
    cur = {"cost": Decimal("110"), "tokens": 2000, "n": 20}
    prev = {"cost": Decimal("100"), "tokens": 1000, "n": 10}
    _with_rows(monkeypatch, [cur], [prev])
    r = await rmu.trend("p", None, FROM_TS, TO_TS, FROM_DT, TO_DT)
    # cost grew 10% vs usage 100% => HEALTHY
    assert r.classification == "HEALTHY"


# ---------------------------------------------------------------------------
# routing_distribution (functional-gaps finding 16b)
# ---------------------------------------------------------------------------


@pytest.fixture
def _passthrough_floor(monkeypatch):
    """Neutralise the checkpoint floor so the fake result-set queue is deterministic.

    floor_dt() issues its own session.execute (cached in-process), which would
    otherwise consume the first queued result set depending on cache warmth.
    """
    async def _floor(_session, dt):
        return dt
    monkeypatch.setattr(rmu.ingest_checkpoint, "floor_dt", _floor)


@pytest.mark.asyncio
async def test_routing_distribution_none_without_db(monkeypatch, _passthrough_floor):
    _no_db(monkeypatch)
    assert await rmu.routing_distribution("p", None, FROM_DT, TO_DT) is None


@pytest.mark.asyncio
async def test_routing_distribution_computes_coverage_and_savings(monkeypatch, _passthrough_floor):
    rows = [
        {"routed_model": "tier-low", "call_count": 3, "tokens": 1000, "cost": 0.0005, "avg_score": 0.4},
        {"routed_model": "tier-mid", "call_count": 2, "tokens": 1000, "cost": 0.005, "avg_score": 0.7},
        # Unrouted traffic: counts toward the denominator, NOT toward coverage (B8).
        {"routed_model": None, "call_count": 5, "tokens": 2000, "cost": 0.02, "avg_score": None},
    ]
    _with_rows(monkeypatch, rows)

    r = await rmu.routing_distribution("p", None, FROM_DT, TO_DT)

    assert r["total_calls"] == 10
    assert r["router_coverage_pct"] == pytest.approx(50.0)
    assert r["total_cost_actual_usd"] == pytest.approx(0.0255)
    # baseline tier-high blended = $10.00/1M -> 4000 tokens = $0.04
    assert r["total_cost_if_frontier_usd"] == pytest.approx(0.04)
    assert r["cost_savings_usd"] == pytest.approx(0.0145)
    assert r["cost_savings_pct"] == pytest.approx(36.25)

    by_tier = {d["routed_to"]: d for d in r["routing_distribution"]}
    assert set(by_tier) == {"tier-high", "tier-low", "tier-mid"}
    assert by_tier["tier-low"]["call_count"] == 3
    assert by_tier["tier-low"]["pct_calls"] == pytest.approx(30.0)
    assert by_tier["tier-mid"]["pct_calls"] == pytest.approx(20.0)
    # Unrouted rows bucket to the baseline tier and therefore save nothing.
    assert by_tier["tier-high"]["cost_saved_usd"] == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_routing_distribution_prices_tier_low_as_cheapest(monkeypatch, _passthrough_floor):
    """Regression guard: the Langfuse path keys its price map on 'tier-frontier'/
    'tier-oss', so 'tier-low' fell through to the frontier default and reported
    ZERO savings — the cheapest tier looked like it saved nothing."""
    rows = [
        {"routed_model": "tier-low", "call_count": 1, "tokens": 1_000_000, "cost": 0.375, "avg_score": 0.3},
    ]
    _with_rows(monkeypatch, rows)

    r = await rmu.routing_distribution("p", None, FROM_DT, TO_DT)
    saved = r["routing_distribution"][0]["cost_saved_usd"]
    # 1M tokens: $10.00 at tier-high vs $0.375 at tier-low.
    assert saved == pytest.approx(10.00 - 0.375)
    assert saved > 0


@pytest.mark.asyncio
async def test_routing_distribution_empty_window_is_a_real_answer(monkeypatch, _passthrough_floor):
    _with_rows(monkeypatch, [])
    r = await rmu.routing_distribution("p", None, FROM_DT, TO_DT)
    assert r is not None            # None means "no read model", not "no data"
    assert r["total_calls"] == 0
    assert r["routing_distribution"] == []
    assert r["router_coverage_pct"] == 0.0
    assert r["cost_savings_usd"] is None


@pytest.mark.asyncio
async def test_routing_distribution_null_savings_without_token_basis(monkeypatch, _passthrough_floor):
    """B8: with no token basis we report null, never a fabricated $0 that reads
    as 'no opportunity'."""
    rows = [
        {"routed_model": "tier-mid", "call_count": 4, "tokens": 0, "cost": 0.01, "avg_score": 0.5},
    ]
    _with_rows(monkeypatch, rows)

    r = await rmu.routing_distribution("p", None, FROM_DT, TO_DT)
    assert r["total_calls"] == 4
    assert r["total_cost_if_frontier_usd"] is None
    assert r["cost_savings_usd"] is None
    assert r["cost_savings_pct"] is None
