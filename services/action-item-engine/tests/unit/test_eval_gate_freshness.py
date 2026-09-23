"""Eval-gate freshness tests (p5-eval-gate-freshness) — SAFETY-CRITICAL.

The eval gate authorizes applying cost levers (e.g. model_downgrade). A stale
passing eval score must NEVER unlock an apply. These tests verify every score
path is time-scoped by AEP_EVAL_FRESHNESS_HOURS and fails closed when the
freshness timestamp is missing or the score is too old.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from domains.eval_gate import gate as action_items
from domains.eval_gate.gate import (
    _EVAL_RESULTS,
    _fresh_durable_eval_score,
    check_eval_gate,
)

ITEM_ID = "11111111-1111-1111-1111-111111111111"
THRESHOLD = 0.7


@pytest.fixture(autouse=True)
def _clear_eval_cache(monkeypatch):
    # The code default AEP_EVAL_FRESHNESS_HOURS is intentionally very large
    # (effectively no expiry) so demo/long-lived envs keep a passed gate. These
    # tests exercise the freshness LOGIC, so pin an explicit 24h window via the
    # documented env override (which check_eval_gate reads through
    # _get_eval_freshness_hours) — matching how a strict prod env is configured.
    monkeypatch.setenv("AEP_EVAL_FRESHNESS_HOURS", "24")
    _EVAL_RESULTS.clear()
    yield
    _EVAL_RESULTS.clear()


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _make_pool(row):
    """Return a mock asyncpg pool whose acquire() is an async context manager
    yielding a conn whose fetchrow returns `row` (or raises if `row` is an
    Exception)."""
    conn = MagicMock()
    if isinstance(row, Exception):
        conn.fetchrow = AsyncMock(side_effect=row)
    else:
        conn.fetchrow = AsyncMock(return_value=row)
    acquire_cm = MagicMock()
    acquire_cm.__aenter__ = AsyncMock(return_value=conn)
    acquire_cm.__aexit__ = AsyncMock(return_value=None)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire_cm)
    return pool


def _make_langfuse(data=None, error: Exception | None = None):
    client = MagicMock()
    if error is not None:
        client.scores.get_many = AsyncMock(side_effect=error)
    else:
        result = MagicMock()
        result.data = data if data is not None else []
        client.scores.get_many = AsyncMock(return_value=result)
    return client


# ---------------------------------------------------------------------------
# 1. _fresh_durable_eval_score unit behaviour
# ---------------------------------------------------------------------------
def test_fresh_durable_returns_value_when_fresh():
    now = datetime.now(timezone.utc)
    payload = {"_eval_score": 0.9, "_eval_score_at": _iso(now - timedelta(hours=1))}
    assert _fresh_durable_eval_score(payload, 24, now=now) == 0.9


def test_fresh_durable_returns_none_when_expired():
    now = datetime.now(timezone.utc)
    payload = {"_eval_score": 0.9, "_eval_score_at": _iso(now - timedelta(hours=48))}
    assert _fresh_durable_eval_score(payload, 24, now=now) is None


def test_fresh_durable_returns_none_when_timestamp_missing():
    payload = {"_eval_score": 0.9}
    assert _fresh_durable_eval_score(payload, 24) is None


def test_fresh_durable_returns_none_when_unparseable():
    payload = {"_eval_score": 0.9, "_eval_score_at": "not-a-timestamp"}
    assert _fresh_durable_eval_score(payload, 24) is None


def test_fresh_durable_handles_naive_timestamp():
    now = datetime.now(timezone.utc)
    naive = now.replace(tzinfo=None) - timedelta(hours=1)
    payload = {"_eval_score": 0.8, "_eval_score_at": naive.isoformat()}
    assert _fresh_durable_eval_score(payload, 24, now=now) == 0.8


# ---------------------------------------------------------------------------
# 2. check_eval_gate: fresh durable score >= threshold -> True
# ---------------------------------------------------------------------------
async def test_gate_fresh_durable_score_unlocks():
    now = datetime.now(timezone.utc)
    row = {"s": "0.95", "at": _iso(now - timedelta(hours=1))}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is True


# ---------------------------------------------------------------------------
# 3. STALE durable score does NOT unlock; langfuse empty -> False
# ---------------------------------------------------------------------------
async def test_gate_stale_durable_score_does_not_unlock():
    now = datetime.now(timezone.utc)
    row = {"s": "0.95", "at": _iso(now - timedelta(hours=100))}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is False


# ---------------------------------------------------------------------------
# 4. Legacy durable score with NO _eval_score_at -> fail-closed -> False
# ---------------------------------------------------------------------------
async def test_gate_legacy_durable_without_timestamp_fails_closed():
    row = {"s": "0.95", "at": None}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is False


# ---------------------------------------------------------------------------
# 5. Stale in-process cache entry does NOT unlock
# ---------------------------------------------------------------------------
async def test_gate_stale_cache_entry_does_not_unlock():
    old = datetime.now(timezone.utc) - timedelta(hours=100)
    _EVAL_RESULTS[ITEM_ID] = (0.99, old)
    row = {"s": None, "at": None}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is False


async def test_gate_fresh_cache_entry_unlocks():
    now = datetime.now(timezone.utc)
    _EVAL_RESULTS[ITEM_ID] = (0.99, now - timedelta(minutes=5))
    row = {"s": None, "at": None}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is True


# ---------------------------------------------------------------------------
# 6. Langfuse scores.get_many called WITH a from_timestamp kwarg
# ---------------------------------------------------------------------------
async def test_gate_langfuse_called_with_from_timestamp():
    row = {"s": None, "at": None}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool)
    langfuse.scores.get_many.assert_awaited_once()
    _, kwargs = langfuse.scores.get_many.call_args
    assert "from_timestamp" in kwargs
    assert isinstance(kwargs["from_timestamp"], datetime)


async def test_gate_langfuse_recent_score_unlocks():
    row = {"s": None, "at": None}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[MagicMock()])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is True


# ---------------------------------------------------------------------------
# 7. db error AND langfuse error -> False (fail-closed)
# ---------------------------------------------------------------------------
async def test_gate_db_and_langfuse_error_fail_closed():
    pool = _make_pool(RuntimeError("db down"))
    langfuse = _make_langfuse(error=RuntimeError("langfuse down"))
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is False


async def test_gate_respects_custom_freshness_env(monkeypatch):
    monkeypatch.setenv("AEP_EVAL_FRESHNESS_HOURS", "1")
    now = datetime.now(timezone.utc)
    # 2h old — stale under a 1h window even though default 24h would pass.
    row = {"s": "0.95", "at": _iso(now - timedelta(hours=2))}
    pool = _make_pool(row)
    langfuse = _make_langfuse(data=[])
    assert await check_eval_gate(langfuse, ITEM_ID, THRESHOLD, pool=pool) is False
