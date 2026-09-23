"""Ingestion-checkpoint window flooring for the Action-Item Engine.

Regression guard for the "cleared data comes back as optimization opportunities"
bug: the AIE rules read Langfuse directly, so after a manual DB clear (which
stamps ``ingestion_checkpoint`` to ``now()``) the next evaluation cycle would
regenerate opportunities out of pre-cutoff traces — silently undoing the clear
and making the dashboard's Optimize hub inconsistent with every mirror-backed
metric. ``_effective_window_hours`` floors the rule-evaluation window to that
durable cutoff (shared with the economics service) so pre-cutoff traces are never
analyzed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import asyncpg
import pytest

from scheduler import _effective_window_hours, _get_ingest_cutoff


def _pool_returning(cutoff):
    """Build a mock asyncpg pool whose connection returns the given cutoff row."""
    pool = AsyncMock(spec=asyncpg.Pool)
    conn = AsyncMock()
    row = None if cutoff is None else {"cutoff_ts": cutoff}
    conn.fetchrow = AsyncMock(return_value=row)
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)
    return pool


@pytest.mark.asyncio
async def test_get_ingest_cutoff_reads_table(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    ts = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert await _get_ingest_cutoff(_pool_returning(ts)) == ts


@pytest.mark.asyncio
async def test_get_ingest_cutoff_coerces_naive_row_to_utc(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    naive = datetime(2026, 1, 1)  # some drivers return tz-naive timestamps
    assert await _get_ingest_cutoff(_pool_returning(naive)) == naive.replace(tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_get_ingest_cutoff_env_backstop_wins_when_later(monkeypatch):
    table_ts = datetime(2026, 1, 1, tzinfo=timezone.utc)
    env_ts = datetime(2026, 6, 1, tzinfo=timezone.utc)
    monkeypatch.setenv("ECONOMICS_INGEST_CUTOFF", env_ts.isoformat())
    # Effective floor = max(table cutoff, env cutoff), matching economics semantics.
    assert await _get_ingest_cutoff(_pool_returning(table_ts)) == env_ts


@pytest.mark.asyncio
async def test_get_ingest_cutoff_fails_open_none(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    # No pool + no env → no floor.
    assert await _get_ingest_cutoff(None) is None
    # Table read error (e.g. pre-migration) → fail OPEN (None), never abort the cycle.
    pool = AsyncMock()
    pool.acquire.side_effect = RuntimeError("relation ingestion_checkpoint does not exist")
    assert await _get_ingest_cutoff(pool) is None


@pytest.mark.asyncio
async def test_effective_window_unchanged_without_cutoff(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    monkeypatch.delenv("AIE_INGEST_CHECKPOINT_ENABLED", raising=False)
    assert await _effective_window_hours(_pool_returning(None), 24) == 24.0


@pytest.mark.asyncio
async def test_effective_window_unchanged_when_cutoff_is_old(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    old = datetime.now(timezone.utc) - timedelta(days=30)
    # Steady state: cutoff far in the past → full window, zero impact on normal ops.
    assert await _effective_window_hours(_pool_returning(old), 24) == 24.0


@pytest.mark.asyncio
async def test_effective_window_collapses_right_after_clear(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    now_cutoff = datetime.now(timezone.utc)  # a fresh clear stamps now()
    eff = await _effective_window_hours(_pool_returning(now_cutoff), 24)
    # Window collapses toward 0 → rules see no pre-cutoff traces → no stale opportunities.
    assert 0.0 <= eff < 0.1


@pytest.mark.asyncio
async def test_effective_window_ramps_with_post_cutoff_time(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    two_h_ago = datetime.now(timezone.utc) - timedelta(hours=2)
    eff = await _effective_window_hours(_pool_returning(two_h_ago), 24)
    # 2h after a clear only the 2h of genuine post-cutoff traffic is analyzed.
    assert 1.9 <= eff <= 2.1


@pytest.mark.asyncio
async def test_kill_switch_disables_flooring(monkeypatch):
    monkeypatch.delenv("ECONOMICS_INGEST_CUTOFF", raising=False)
    monkeypatch.setenv("AIE_INGEST_CHECKPOINT_ENABLED", "false")
    now_cutoff = datetime.now(timezone.utc)
    # Even with a fresh cutoff, the kill switch preserves the full window (escape hatch).
    assert await _effective_window_hours(_pool_returning(now_cutoff), 24) == 24.0
