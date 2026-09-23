"""Guard against the silent stale-source bug.

Root cause caught here: the metrics sync can report `last_success_at = now`
(green) while reading a database whose `LiteLLM_SpendLogs` stopped growing days
ago — because success is measured by "the query ran", not "the source is live".
This froze the dashboard for 4 days while status showed OK. The guard compares
the newest source row to wall-clock and flags a stale source explicitly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from read_model import evaluate_source_freshness

NOW = datetime(2026, 6, 30, 9, 0, 0, tzinfo=timezone.utc)


def test_fresh_source_not_stale():
    wm = NOW - timedelta(minutes=10)
    r = evaluate_source_freshness(wm, now=NOW, threshold_seconds=6 * 3600)
    assert r["source_stale"] is False
    assert r["source_age_seconds"] == 600
    assert r["source_watermark"] == wm.isoformat()


def test_old_source_is_stale():
    # The exact failure mode: source frozen 4 days ago, sync still "succeeds".
    wm = NOW - timedelta(days=4)
    r = evaluate_source_freshness(wm, now=NOW, threshold_seconds=6 * 3600)
    assert r["source_stale"] is True
    assert r["source_age_seconds"] == 4 * 86400


def test_naive_watermark_treated_as_utc():
    wm = (NOW - timedelta(hours=1)).replace(tzinfo=None)  # naive, as Postgres timestamp returns
    r = evaluate_source_freshness(wm, now=NOW, threshold_seconds=6 * 3600)
    assert r["source_age_seconds"] == 3600
    assert r["source_stale"] is False


def test_no_source_rows_is_stale_but_safe():
    r = evaluate_source_freshness(None, now=NOW, threshold_seconds=6 * 3600)
    assert r["source_watermark"] is None
    assert r["source_age_seconds"] is None
    # An empty source is suspicious (likely wrong DB / no traffic): flag it.
    assert r["source_stale"] is True
