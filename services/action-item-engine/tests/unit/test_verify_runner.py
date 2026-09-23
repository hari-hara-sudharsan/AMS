"""WS5 tests: post-apply verification records history-only outcomes.

improved cost → 'verified'; regressed cost → 'verification_regressed';
missing facts in either window → skip (no history event).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import domains.eval_gate.verify as verify_runner


@pytest.fixture(autouse=True)
def _no_cutoff(monkeypatch):
    """Default: no ingestion cutoff (helper returns None), so existing before/after
    window behavior is unchanged. Individual tests override for clamp scenarios."""
    monkeypatch.setattr(verify_runner, "get_ingest_cutoff", AsyncMock(return_value=None))


def _make_pool(candidate_rows, project_key, before_row, after_row):
    """Build a mock pool+conn. conn.fetch → candidates; fetchval → project key;
    fetchrow → [before, after]; execute → ok."""
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=candidate_rows)
    conn.fetchval = AsyncMock(return_value=project_key)
    conn.fetchrow = AsyncMock(side_effect=[before_row, after_row])
    conn.execute = AsyncMock(return_value="INSERT 0 1")
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)
    return pool


def _candidate():
    return {
        "id": uuid.uuid4(),
        "project_id": uuid.uuid4(),
        "kind": "model_downgrade",
        "feature": "chat",
        "applied_at": datetime.now(timezone.utc) - timedelta(hours=48),
    }


@pytest.mark.asyncio
async def test_verify_improved_records_verified(monkeypatch):
    rec = AsyncMock()
    monkeypatch.setattr(verify_runner, "record_action_item_history", rec)

    pool = _make_pool(
        [_candidate()], "proj-key",
        before_row={"n": 20, "avg_cost": 0.10},
        after_row={"n": 25, "avg_cost": 0.08},
    )
    await verify_runner.verify_applied_items(SimpleNamespace(pool=pool))

    rec.assert_awaited_once()
    assert rec.call_args.kwargs["to_status"] == "verified"


@pytest.mark.asyncio
async def test_verify_regressed_records_regressed(monkeypatch):
    rec = AsyncMock()
    monkeypatch.setattr(verify_runner, "record_action_item_history", rec)

    pool = _make_pool(
        [_candidate()], "proj-key",
        before_row={"n": 20, "avg_cost": 0.08},
        after_row={"n": 25, "avg_cost": 0.20},
    )
    await verify_runner.verify_applied_items(SimpleNamespace(pool=pool))

    rec.assert_awaited_once()
    assert rec.call_args.kwargs["to_status"] == "verification_regressed"


@pytest.mark.asyncio
async def test_verify_no_facts_skips(monkeypatch):
    rec = AsyncMock()
    monkeypatch.setattr(verify_runner, "record_action_item_history", rec)

    pool = _make_pool(
        [_candidate()], "proj-key",
        before_row={"n": 0, "avg_cost": 0.0},   # no pre-apply facts
        after_row={"n": 25, "avg_cost": 0.08},
    )
    await verify_runner.verify_applied_items(SimpleNamespace(pool=pool))

    rec.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_no_pool_noop(monkeypatch):
    rec = AsyncMock()
    monkeypatch.setattr(verify_runner, "record_action_item_history", rec)
    await verify_runner.verify_applied_items(SimpleNamespace(pool=None))
    rec.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_before_window_clamped_skips(monkeypatch):
    """When the ingestion cutoff swallows the entire BEFORE window (applied before a
    DB clear), the item is skipped — no bogus verdict is recorded."""
    rec = AsyncMock()
    monkeypatch.setattr(verify_runner, "record_action_item_history", rec)
    # applied 48h ago; cutoff = now → before window [-24h..applied_at] is entirely
    # pre-cutoff, so before_start clamps past applied_at and the item is skipped.
    monkeypatch.setattr(
        verify_runner, "get_ingest_cutoff",
        AsyncMock(return_value=datetime.now(timezone.utc)),
    )
    pool = _make_pool(
        [_candidate()], "proj-key",
        before_row={"n": 20, "avg_cost": 0.10},
        after_row={"n": 25, "avg_cost": 0.08},
    )
    await verify_runner.verify_applied_items(SimpleNamespace(pool=pool))
    rec.assert_not_awaited()
