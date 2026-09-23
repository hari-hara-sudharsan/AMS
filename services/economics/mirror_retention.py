"""Bounded rolling-window retention for the ``langfuse_scores`` mirror.

The ``langfuse_scores`` table is a **cache** of Langfuse (the source of truth),
not a full replica. Langfuse Cloud holds unbounded history; the mirror keeps only
a bounded rolling window (the retention window) of the score data the economics
service actually serves, so it never grows into a second database. Older scores
are evicted in small, bounded batches to protect the shared Azure Postgres.
Queries for windows older than the retention window fall back to live Langfuse
(the SSoT) via the serve-path guard in ``read_model_metrics``.

Flag-gated, default OFF. Enabling ``ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED``
turns the mirror into a true bounded cache. Retention defaults to 120 days -- at
least the 90d maximum dashboard window plus a 30d margin for late-arriving scores
and backfill -- so eviction never removes data inside any served fixed window.

Design pillars
--------------
* **Cache, not DB** -- bounded, reconstructible from Langfuse. Wiping the mirror
  is safe (a cold-start latency hit, not data loss): the next sync backfills it.
* **Bounded blast radius** -- eviction deletes in batches of ``_batch_size`` with a
  per-run cap (``_max_per_run``); a first run against a long-unbounded table drains
  over multiple hourly cycles instead of one giant lock-holding DELETE.
* **Never fatal** -- ``evict_once`` is best-effort; it logs and returns partial
  progress on error, never raising into the sync loop.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

log = logging.getLogger(__name__)

_TRUTHY = {"1", "true", "yes"}

# Retention must never fall below the maximum served fixed window (90d); a smaller
# value would evict data a dashboard query still needs.
_MIN_RETENTION_DAYS = 90
_DEFAULT_RETENTION_DAYS = 120
_DEFAULT_BATCH = 5000
_DEFAULT_MAX_PER_RUN = 50000

# The ADR-001 ClickHouse-escalation trigger (traces/month sustained 2+ months).
CLICKHOUSE_TRIGGER_PER_MONTH = 100_000


def eviction_enabled() -> bool:
    """True only when ``ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED`` is truthy."""
    return (
        os.environ.get("ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED", "").strip().lower()
        in _TRUTHY
    )


def retention_days() -> int:
    """Retention window in days (env ``ECONOMICS_SCORES_MIRROR_RETENTION_DAYS``).

    Clamped to a floor of 90 days so eviction can never truncate a served window.
    """
    try:
        d = int(os.environ.get("ECONOMICS_SCORES_MIRROR_RETENTION_DAYS", _DEFAULT_RETENTION_DAYS))
    except (TypeError, ValueError):
        return _DEFAULT_RETENTION_DAYS
    return max(d, _MIN_RETENTION_DAYS)


def _batch_size() -> int:
    try:
        return max(1, int(os.environ.get("ECONOMICS_SCORES_MIRROR_EVICT_BATCH", _DEFAULT_BATCH)))
    except (TypeError, ValueError):
        return _DEFAULT_BATCH


def _max_per_run() -> int:
    try:
        return max(1, int(os.environ.get("ECONOMICS_SCORES_MIRROR_EVICT_MAX_PER_RUN", _DEFAULT_MAX_PER_RUN)))
    except (TypeError, ValueError):
        return _DEFAULT_MAX_PER_RUN


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def evict_once(session) -> dict:
    """Delete scores older than the retention window in small bounded batches.

    ``session`` is an AsyncSession. Returns a stats dict describing the run. It is
    a no-op (``deleted=0``) when disabled, and best-effort on error: it logs, rolls
    back the in-flight batch, and returns the progress made -- it never raises into
    the caller (the hourly sync loop).

    The per-batch ``DELETE ... WHERE id IN (SELECT id ... ORDER BY timestamp LIMIT
    n)`` keeps each statement bounded; the outer loop stops at ``_max_per_run`` so a
    first run over a long-unbounded table amortizes across cycles rather than doing
    one lock-holding delete.
    """
    if not eviction_enabled():
        return {"enabled": False, "deleted": 0, "batches": 0, "capped": False}

    cutoff = _utc_now() - timedelta(days=retention_days())
    batch = _batch_size()
    cap = _max_per_run()
    deleted = 0
    batches = 0
    capped = False
    t0 = time.perf_counter()
    try:
        while deleted < cap:
            this_batch = min(batch, cap - deleted)
            result = await session.execute(
                sa.text(
                    """
                    DELETE FROM langfuse_scores
                    WHERE id IN (
                        SELECT id FROM langfuse_scores
                        WHERE timestamp < :cutoff
                        ORDER BY timestamp
                        LIMIT :lim
                    )
                    """
                ),
                {"cutoff": cutoff, "lim": this_batch},
            )
            n = int(getattr(result, "rowcount", 0) or 0)
            await session.commit()
            deleted += n
            batches += 1
            if n < this_batch:
                break  # fewer rows than asked for => the window is fully drained
        else:
            capped = True  # exited on the per-run cap; more may remain for next cycle
        ms = (time.perf_counter() - t0) * 1000.0
        if deleted:
            log.info(
                "mirror_retention: evicted %d rows in %d batch(es) (cutoff=%s, capped=%s, %.0fms)",
                deleted, batches, cutoff.isoformat(), capped, ms,
            )
        return {
            "enabled": True,
            "deleted": deleted,
            "batches": batches,
            "capped": capped,
            "cutoff": cutoff.isoformat(),
            "retention_days": retention_days(),
            "ms": ms,
        }
    except Exception as exc:  # noqa: BLE001 -- eviction must never break the sync loop
        log.warning("mirror_retention.evict_once failed after %d rows: %s", deleted, exc)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {"enabled": True, "deleted": deleted, "batches": batches, "error": str(exc)}


async def mirror_stats(session) -> dict:
    """Pressure gauge: mirror size, time span, estimated traces/month, and distance
    to the ADR-001 ClickHouse-escalation trigger, so the escalation point is
    observable rather than a surprise.

    ``est_traces_per_month`` is a proxy: distinct ``trace_id`` seen in the last 30
    days (outcome scores are ~1 per trace). Best-effort; returns an ``error`` key on
    failure and whatever else it collected.
    """
    out: dict = {
        "retention_days": retention_days(),
        "eviction_enabled": eviction_enabled(),
        "clickhouse_trigger_per_month": CLICKHOUSE_TRIGGER_PER_MONTH,
    }
    try:
        row = (await session.execute(sa.text(
            "SELECT count(*) AS rows, min(timestamp) AS oldest, max(timestamp) AS newest "
            "FROM langfuse_scores"
        ))).mappings().first()
        rows = int(row["rows"]) if row and row["rows"] is not None else 0
        oldest = row["oldest"] if row else None
        newest = row["newest"] if row else None
        out["rows"] = rows
        out["oldest_ts"] = oldest.isoformat() if oldest else None
        out["newest_ts"] = newest.isoformat() if newest else None
        out["span_days"] = (
            (newest - oldest).total_seconds() / 86400.0
            if (oldest and newest and newest > oldest) else None
        )
        est = (await session.execute(sa.text(
            "SELECT count(DISTINCT trace_id) AS n FROM langfuse_scores "
            "WHERE timestamp >= :since AND trace_id IS NOT NULL"
        ), {"since": _utc_now() - timedelta(days=30)})).scalar()
        est = int(est) if est is not None else 0
        out["est_traces_per_month"] = float(est)
        out["pct_to_clickhouse_trigger"] = round(100.0 * est / CLICKHOUSE_TRIGGER_PER_MONTH, 1)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
    return out
