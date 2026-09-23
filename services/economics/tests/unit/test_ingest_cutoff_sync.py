"""Tests for the ingestion-cutoff floor wired into the spend + scores syncs.

Covers the 4-case spend WHERE builder (the no-watermark cutoff clause is what
closes the full-table re-scan after a DB clear) and the scores from_ts floor.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import ingest_checkpoint
import read_model
from read_model import SyncWatermark

UTC = timezone.utc


@pytest.fixture(autouse=True)
def _reset_cache():
    ingest_checkpoint._invalidate_cache()
    yield
    ingest_checkpoint._invalidate_cache()


def _capture_session():
    """Session whose execute() records the SQL + params and returns 0 rows."""
    session = MagicMock()
    cap: dict = {}

    async def _execute(clause, params=None):
        cap["sql"] = str(clause)
        cap["params"] = params or {}
        res = MagicMock()
        res.mappings.return_value.all.return_value = []
        return res

    session.execute = AsyncMock(side_effect=_execute)
    return session, cap


_COLS = ["request_id", "startTime", "spend", "prompt_tokens", "completion_tokens"]


# --- spend WHERE builder (4 cases) -----------------------------------------


@patch("read_model.spend_table_columns", new_callable=AsyncMock)
async def test_spend_no_watermark_no_cutoff_has_no_where(mock_cols):
    mock_cols.return_value = _COLS
    session, cap = _capture_session()
    await read_model.fetch_litellm_spend_batch(session, SyncWatermark(None, None), cutoff=None)
    assert "WHERE" not in cap["sql"]


@patch("read_model.spend_table_columns", new_callable=AsyncMock)
async def test_spend_cutoff_only_floors_full_scan(mock_cols):
    mock_cols.return_value = _COLS
    session, cap = _capture_session()
    cutoff = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    await read_model.fetch_litellm_spend_batch(session, SyncWatermark(None, None), cutoff=cutoff)
    # the critical post-clear case: a floor instead of an empty (full-scan) WHERE
    assert 'WHERE "startTime" >= :cutoff' in cap["sql"]
    assert "last_start" not in cap["sql"]
    # cutoff bound as NAIVE utc (LiteLLM_SpendLogs.startTime is naive)
    assert cap["params"]["cutoff"] == datetime(2026, 6, 1, 12, 0)
    assert cap["params"]["cutoff"].tzinfo is None


@patch("read_model.spend_table_columns", new_callable=AsyncMock)
async def test_spend_watermark_only_keeps_keyset(mock_cols):
    mock_cols.return_value = _COLS
    session, cap = _capture_session()
    wm = SyncWatermark(datetime(2026, 5, 1, tzinfo=UTC), "r-1")
    await read_model.fetch_litellm_spend_batch(session, wm, cutoff=None)
    assert '"startTime" > :last_start' in cap["sql"]
    assert ":cutoff" not in cap["sql"]


@patch("read_model.spend_table_columns", new_callable=AsyncMock)
async def test_spend_watermark_and_cutoff_are_anded(mock_cols):
    mock_cols.return_value = _COLS
    session, cap = _capture_session()
    wm = SyncWatermark(datetime(2026, 5, 1, tzinfo=UTC), "r-1")
    cutoff = datetime(2026, 6, 1, tzinfo=UTC)
    await read_model.fetch_litellm_spend_batch(session, wm, cutoff=cutoff)
    assert "last_start" in cap["sql"]
    assert '"startTime" >= :cutoff' in cap["sql"]
    assert " AND " in cap["sql"]


# --- scores from_ts floor --------------------------------------------------


def _no_watermark_session():
    session = MagicMock()

    async def _execute(clause, params=None):
        res = MagicMock()
        res.fetchone.return_value = None  # no watermark -> backfill branch
        return res

    session.execute = AsyncMock(side_effect=_execute)
    return session


@patch("fetchers.fetch_langfuse_scores", new_callable=AsyncMock)
@patch("ingest_checkpoint.get_ingest_cutoff", new_callable=AsyncMock)
async def test_scores_from_ts_floored_to_cutoff(mock_cutoff, mock_fetch):
    # backfill would reach 7 days back; the cutoff (1 day back) must floor it.
    cutoff = read_model.utc_now() - timedelta(days=1)
    mock_cutoff.return_value = cutoff
    mock_fetch.return_value = []  # no scores -> sync returns early
    session = _no_watermark_session()

    await read_model.sync_scores_once(session, client=MagicMock())

    assert mock_fetch.await_count == 1
    from_ts = mock_fetch.await_args.args[1]  # fetch_langfuse_scores(client, from_ts, to_ts)
    assert from_ts == cutoff  # floored above the 7-day backfill


@patch("fetchers.fetch_langfuse_scores", new_callable=AsyncMock)
@patch("ingest_checkpoint.get_ingest_cutoff", new_callable=AsyncMock)
async def test_scores_no_cutoff_uses_backfill(mock_cutoff, mock_fetch):
    mock_cutoff.return_value = None  # no floor
    mock_fetch.return_value = []
    session = _no_watermark_session()

    before = read_model.utc_now() - timedelta(days=read_model.SCORES_INITIAL_BACKFILL_DAYS)
    await read_model.sync_scores_once(session, client=MagicMock())

    from_ts = mock_fetch.await_args.args[1]
    # ~7 days back (backfill), not floored
    assert abs((from_ts - before).total_seconds()) < 5


def _capture_scores_session(captured: dict):
    """Fake session that records the langfuse_scores INSERT row batch and returns
    no watermark / empty joins for everything else."""
    session = MagicMock()

    async def _execute(clause, params=None):
        sql = str(clause)
        if "INSERT INTO langfuse_scores" in sql:
            captured["insert_rows"] = params  # list[dict] of rows about to be written
        res = MagicMock()
        res.mappings.return_value.all.return_value = []
        res.fetchone.return_value = None
        res.first.return_value = None
        return res

    session.execute = AsyncMock(side_effect=_execute)
    session.commit = AsyncMock()
    return session


@patch("read_model.update_sync_state", new_callable=AsyncMock)
@patch("read_model.resolve_project_ids", new_callable=AsyncMock)
@patch("fetchers.fetch_langfuse_scores", new_callable=AsyncMock)
@patch("ingest_checkpoint.get_ingest_cutoff", new_callable=AsyncMock)
async def test_scores_store_side_cutoff_floor_drops_pre_cutoff(
    mock_cutoff, mock_fetch, mock_rpi, mock_uss
):
    # Defense-in-depth: even if a pre-cutoff score slips into the fetch result
    # (e.g. a naive-watermark from_ts that failed to floor), it must NEVER be
    # written to the mirror. Only the post-cutoff score is stored.
    cutoff = datetime(2026, 7, 2, 8, 0, tzinfo=UTC)
    mock_cutoff.return_value = cutoff
    mock_rpi.return_value = {}
    mock_fetch.return_value = [
        {"source_score_id": "old", "trace_id": "t-old", "name": "outcome",
         "value": 1.0, "timestamp": "2026-06-26T06:46:49Z"},   # PRE-cutoff -> dropped
        {"source_score_id": "new", "trace_id": "t-new", "name": "outcome",
         "value": 1.0, "timestamp": "2026-07-02T09:00:00Z"},   # POST-cutoff -> kept
    ]
    captured: dict = {}
    session = _capture_scores_session(captured)

    stored = await read_model.sync_scores_once(session, client=MagicMock())

    assert stored == 1
    ids = {r["source_score_id"] for r in captured["insert_rows"]}
    assert ids == {"new"}  # the pre-cutoff score was dropped by the store-side floor


@patch("read_model.update_sync_state", new_callable=AsyncMock)
@patch("read_model.resolve_project_ids", new_callable=AsyncMock)
@patch("fetchers.fetch_langfuse_scores", new_callable=AsyncMock)
@patch("ingest_checkpoint.get_ingest_cutoff", new_callable=AsyncMock)
async def test_scores_store_side_no_cutoff_keeps_all(
    mock_cutoff, mock_fetch, mock_rpi, mock_uss
):
    # No checkpoint (fresh deploy): the store-side floor is a no-op, all scores kept.
    mock_cutoff.return_value = None
    mock_rpi.return_value = {}
    mock_fetch.return_value = [
        {"source_score_id": "a", "trace_id": "t-a", "name": "outcome",
         "value": 1.0, "timestamp": "2026-06-26T06:46:49Z"},
        {"source_score_id": "b", "trace_id": "t-b", "name": "outcome",
         "value": 1.0, "timestamp": "2026-07-02T09:00:00Z"},
    ]
    captured: dict = {}
    session = _capture_scores_session(captured)

    stored = await read_model.sync_scores_once(session, client=MagicMock())

    assert stored == 2
    ids = {r["source_score_id"] for r in captured["insert_rows"]}
    assert ids == {"a", "b"}
