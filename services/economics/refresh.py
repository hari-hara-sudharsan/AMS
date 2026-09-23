"""Overview refresh orchestration: sync LiteLLM spend logs into the AEP read model
and rebuild overview snapshots for every project and window.

Two entry points use this:
  - the 24h background loop in main.py (automatic consistency)
  - the manual POST /metrics/sync endpoint (the dashboard Sync button)

Both run the same `refresh_all()` cycle: sync facts -> recompute rollups
(inside sync) -> rebuild snapshots for `all` + each known project across the
common windows.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

import database
from cache import force_stale_facts_endpoints, force_stale_scores_endpoints
from read_model import (
    evaluate_source_freshness,
    parse_window,
    prime_overview_cache,
    recompute_daily_rollups,
    recompute_snapshot,
    sync_once,
    sync_scores_once,
)

logger = logging.getLogger(__name__)

# Windows that get a pre-built snapshot every refresh cycle. qtd/ytd are included
# so the calendar-to-date windows the dashboard offers stay fresh — otherwise a
# snapshot computed once is served at any age and never recomputed on reads,
# freezing those windows at their first-computed value.
REFRESH_WINDOWS = ("24h", "7d", "30d", "mtd", "qtd", "ytd")

# In-memory status of the most recent refresh cycle (for GET /metrics/refresh-status).
_last_status: dict[str, Any] = {
    "last_run_at": None,
    "rows_synced": None,
    "snapshots_written": None,
    "duration_ms": None,
    "error": None,
    "is_running": False,
}

# Guard so the async Sync button (POST /metrics/sync) never starts two overlapping
# cycles. Single-process economics (--workers 1) makes a module-level flag safe.
_is_running: bool = False


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_last_status() -> dict[str, Any]:
    return {**_last_status, "is_running": _is_running}


def get_is_running() -> bool:
    return _is_running


async def run_refresh_background(limit: int = 1000) -> None:
    """Fire-and-forget wrapper for the manual Sync button's async path.

    Runs one full refresh cycle with running-state tracking so the endpoint can
    return 202 immediately and GET /metrics/refresh-status reflects progress.
    Never raises: a failed cycle is recorded in ``_last_status['error']``.
    """
    global _is_running  # noqa: PLW0603
    if _is_running:
        return
    _is_running = True
    _last_status["is_running"] = True
    # Same watchdog as refresh_loop: a hung cycle must never leave _is_running
    # stuck True (that would 409 every future manual sync until restart).
    timeout = int(os.environ.get("REFRESH_TIMEOUT_SECONDS", "300"))
    try:
        status = await asyncio.wait_for(run_refresh_once(limit=limit), timeout=timeout)
        logger.info("manual sync cycle ok: %s", status)
    except asyncio.TimeoutError:
        _last_status.update(
            error=f"manual sync timed out after {timeout}s",
            last_run_at=_utc_now().isoformat(),
        )
        logger.warning("manual sync cycle timed out after %ss", timeout)
    except Exception as exc:  # noqa: BLE001
        _last_status.update(error=str(exc), last_run_at=_utc_now().isoformat())
        logger.warning("manual sync cycle failed: %s", exc)
    finally:
        _is_running = False
        _last_status["is_running"] = False


async def list_refresh_targets(session: AsyncSession) -> list[str]:
    """Return ['all'] + every project key that actually has facts.

    Registered-but-empty projects (in the `projects` table with zero traffic)
    are intentionally excluded so we don't spend the per-snapshot query budget
    rebuilding empty payloads every cycle. Those get a snapshot lazily on first
    view instead. This roughly halves the snapshot count on typical data.
    """
    result = await session.execute(
        sa.text(
            "SELECT DISTINCT project_key FROM llm_call_facts WHERE project_key IS NOT NULL AND project_key <> ''"
        )
    )
    keys = sorted({row[0] for row in result.fetchall() if row[0]})
    return ["all", *keys]


async def refresh_all(session: AsyncSession, limit: int = 1000) -> dict[str, Any]:
    """One full refresh cycle: sync new spend logs, then rebuild all snapshots.

    Returns a status dict consumed by the Sync endpoint and the status loop.
    """
    started = _utc_now()

    # Drain the full backlog: sync_once pulls up to `limit` rows per call, so a
    # backlog larger than `limit` would otherwise need many days of 24h cycles to
    # catch up. Loop until a batch comes back short (no more rows). Cap the number
    # of batches so a misbehaving source can never spin forever.
    max_batches = int(os.environ.get("REFRESH_MAX_BATCHES", "50"))
    rows_synced = 0
    for _ in range(max_batches):
        n = await sync_once(session, limit=limit)
        rows_synced += n
        if n < limit:
            break

    # Best-effort: poll Langfuse eval scores into the langfuse_scores mirror so the
    # scores cutover (ECONOMICS_SCORES_SOURCE=read_model) has fresh data to serve.
    # Never fatal — a scores-sync failure must not break the facts refresh cycle.
    try:
        scores_synced = await sync_scores_once(session)
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("refresh_all: scores sync failed (non-fatal): %s", exc)
        scores_synced = 0

    # Always rebuild recent rollups so the rollup-backed snapshot compute reads
    # fresh aggregates even when this sync brought 0 new facts. The range covers
    # the widest snapshot window (30d / mtd) plus a late-arrival lookback. The
    # rollup table is small, so a full DELETE+INSERT for this range is cheap.
    from datetime import timedelta  # noqa: PLC0415
    lookback = int(os.environ.get("REFRESH_LOOKBACK_DAYS", "2"))
    today = _utc_now().date()
    await recompute_daily_rollups(session, today - timedelta(days=30 + lookback), today)
    await session.commit()

    targets = await list_refresh_targets(session)
    jobs = [(pk, w) for pk in targets for w in REFRESH_WINDOWS]

    # Rebuild snapshots concurrently. Each snapshot is ~8 sequential queries; over
    # a high-latency shared Postgres that serial work dominated the cycle time.
    # Run them on independent pooled sessions, bounded so we never exhaust the
    # small shared connection pool. Rollups were committed above, so every task
    # reads consistent aggregates.
    # Snapshot fan-out runs on the BACKGROUND engine so a 60s refresh cycle can
    # never consume the small serving pool that the dashboard reads depend on.
    maker = database.get_bg_session_maker()
    if maker is None:
        raise RuntimeError("DATABASE_URL is required for overview refresh")

    # Warm the pool first: open one connection before the fan-out so we don't fire
    # several cold TLS handshakes to Azure Postgres simultaneously (which amplifies
    # WinError 121). After this the pool has a live connection to clone from.
    await database.warm_pool(use_bg=True)

    # refresh_all itself owns one background session for the sync/rollup work.
    # With the background pool now at size=4, overflow=1 (5 total), 4 snapshot
    # sessions can run alongside it; a retry briefly dips into the overflow slot.
    concurrency = max(1, int(os.environ.get("REFRESH_SNAPSHOT_CONCURRENCY", "4")))
    sem = asyncio.Semaphore(concurrency)
    snap_retries = max(1, int(os.environ.get("REFRESH_SNAPSHOT_RETRIES", "3")))

    async def _recompute_one(project_key: str, window: str) -> None:
        window_label, from_dt, to_dt = parse_window(window)
        for attempt in range(snap_retries):
            try:
                async with sem:
                    async with maker() as snap_session:
                        payload = await recompute_snapshot(snap_session, project_key, window_label, from_dt, to_dt)
                # Phase 0.3 pre-warm: seed the in-process overview cache with the
                # payload we just computed so the first read after a sync is served
                # from memory instead of re-loading the snapshot from Azure Postgres.
                prime_overview_cache(project_key, window_label, payload)
                return
            except Exception as exc:  # noqa: BLE001
                if not database.is_transient_db_error(exc) or attempt == snap_retries - 1:
                    raise
                logger.warning(
                    "snapshot %s/%s transient error (attempt %d/%d): %s — retrying",
                    project_key, window, attempt + 1, snap_retries, exc,
                )
                await asyncio.sleep(1.0 * (2 ** attempt))

    # One project/window's exhausted-retries failure must not cancel every
    # other still-pending job in the fan-out (asyncio.gather without
    # return_exceptions=True aborts the whole batch on the first raise) —
    # that would leave later-scheduled projects on a stale snapshot for a
    # full refresh cycle even though their own recompute never ran or failed.
    results = await asyncio.gather(*(_recompute_one(pk, w) for pk, w in jobs), return_exceptions=True)
    failures = [(pk, w, r) for (pk, w), r in zip(jobs, results) if isinstance(r, Exception)]
    for pk, w, exc in failures:
        logger.warning("snapshot %s/%s failed after retries: %s", pk, w, exc)
    snapshots_written = len(jobs) - len(failures)

    # Bust the per-endpoint metrics cache so the next dashboard request
    # recomputes from fresh facts instead of serving the now-stale payload.
    # We only invalidate windows that were just refreshed — other windows
    # (24h) are already live DB queries and have no cache entries to worry about.
    busted = await force_stale_scores_endpoints()
    logger.debug("force_stale_scores_endpoints marked %d cache rows stale", busted)

    # Facts-derived endpoints (cost-per-task, cost-by-feature, etc.) each have
    # their own independent cache row keyed by (project, feature, endpoint,
    # window). Bust unconditionally every cycle (like force_stale_scores_endpoints
    # above, which has no rows_synced guard either) — a quiet cycle's UPDATE is
    # cheap, and gating on rows_synced > 0 left already-stale rows from BEFORE
    # this invalidation existed permanently stuck if a later cycle happened to
    # sync zero new rows (observed live: a manual Sync with no new traffic did
    # not clear a pre-existing stale row).
    facts_busted = await force_stale_facts_endpoints()
    logger.debug("force_stale_facts_endpoints marked %d cache rows stale", facts_busted)

    # Source-freshness guard: compare the newest UPSTREAM spend-log row to the
    # wall clock. A successful sync against a dead/wrong DB (source frozen days
    # ago) otherwise reports green forever — the bug that silently froze the
    # read-model for 4 days. Surface it in status and log loudly.
    source_freshness: dict[str, Any] = {"source_watermark": None, "source_age_seconds": None, "source_stale": None}
    try:
        src_wm = (await session.execute(
            sa.text('SELECT MAX("startTime") FROM "LiteLLM_SpendLogs"')
        )).scalar()
        source_freshness = evaluate_source_freshness(src_wm)
        if source_freshness["source_stale"]:
            logger.warning(
                "SOURCE STALE: newest LiteLLM_SpendLogs row is %ss old (watermark=%s). "
                "The sync 'succeeded' but the upstream source is not advancing — "
                "likely the wrong/dead DATABASE_URL database. Dashboard metrics will be stale.",
                source_freshness["source_age_seconds"], source_freshness["source_watermark"],
            )
    except Exception as exc:  # noqa: BLE001 — never let the guard break a refresh
        logger.warning("source-freshness check failed (%s)", exc)

    duration_ms = round((_utc_now() - started).total_seconds() * 1000, 1)
    status = {
        "rows_synced": rows_synced,
        "scores_synced": scores_synced,
        "targets": len(targets),
        "windows": len(REFRESH_WINDOWS),
        "snapshots_written": snapshots_written,
        "snapshots_failed": [f"{pk}/{w}" for pk, w, _ in failures],
        "duration_ms": duration_ms,
        "error": None,
        **source_freshness,
    }
    # Record the cycle in shared status so GET /metrics/refresh-status reflects
    # both the manual Sync button and the background loop.
    _last_status.update(status)
    _last_status["last_run_at"] = _utc_now().isoformat()
    return status


async def run_refresh_once(limit: int = 1000) -> dict[str, Any]:
    """Create an engine/session and run one refresh cycle (used by the loop)."""
    database.create_engine()
    maker = database.get_bg_session_maker()
    if maker is None:
        raise RuntimeError("DATABASE_URL is required for overview refresh")
    # Retry the whole cycle on transient connect/handshake failures so the daily
    # loop survives the 3-6s Azure TLS flaps the same way the Sync button does.
    # Runs on the BACKGROUND engine (use_bg=True) to keep serving slots free.
    return await database.run_with_session(
        lambda session: refresh_all(session, limit=limit), use_bg=True
    )


async def refresh_loop() -> None:
    """Background loop: warm snapshots shortly after boot, then every 24h.

    Controlled by env:
      OVERVIEW_REFRESH_ENABLED  (checked by the caller before starting this)
      REFRESH_INTERVAL_SECONDS  default 86400 (24h)
      REFRESH_TIMEOUT_SECONDS   default 120  (per-cycle hard cap)
      REFRESH_INITIAL_DELAY_SECONDS default 15 (let the app finish booting)
      REFRESH_ERROR_BACKOFF_SECONDS default 30 (retry gap after a FAILED cycle)
    Never raises out of the loop; failures are logged and recorded.
    """
    # Default 1h (was 24h): a 24h cycle left the dashboard showing days-old
    # numbers between manual Syncs. Reads stay fast (snapshot lookup); this just
    # keeps the snapshot fresher. Override with REFRESH_INTERVAL_SECONDS.
    interval = int(os.environ.get("REFRESH_INTERVAL_SECONDS", "3600"))
    timeout = int(os.environ.get("REFRESH_TIMEOUT_SECONDS", "120"))
    initial_delay = int(os.environ.get("REFRESH_INITIAL_DELAY_SECONDS", "15"))
    # After a FAILED/timed-out cycle, retry quickly with capped exponential
    # backoff instead of sleeping the full `interval`. This is what keeps the
    # dashboard from going empty for up to an hour after a deploy: on a cold
    # start economics can race ahead of control-plane's `alembic upgrade head`,
    # so the first refresh hits "relation ... does not exist"; without a short
    # retry the read-model would then stay unbuilt until the next hourly tick.
    error_backoff = int(os.environ.get("REFRESH_ERROR_BACKOFF_SECONDS", "30"))
    error_backoff_max = int(os.environ.get("REFRESH_ERROR_BACKOFF_MAX_SECONDS", "300"))

    try:
        await asyncio.sleep(initial_delay)
    except asyncio.CancelledError:
        return

    consecutive_failures = 0
    while True:
        failed = False
        try:
            status = await asyncio.wait_for(run_refresh_once(), timeout=timeout)
            logger.info("overview refresh cycle ok: %s", status)
        except asyncio.CancelledError:
            logger.info("overview refresh loop cancelled")
            return
        except asyncio.TimeoutError:
            failed = True
            _last_status.update(error=f"refresh timed out after {timeout}s", last_run_at=_utc_now().isoformat())
            logger.warning("overview refresh cycle timed out after %ss", timeout)
        except Exception as exc:  # noqa: BLE001
            failed = True
            _last_status.update(error=str(exc), last_run_at=_utc_now().isoformat())
            logger.warning("overview refresh cycle failed: %s", exc)

        if failed:
            consecutive_failures += 1
            # Exponential backoff capped at error_backoff_max, but never longer
            # than the normal interval.
            sleep_for = min(error_backoff * (2 ** (consecutive_failures - 1)), error_backoff_max, interval)
            logger.info(
                "overview refresh: retrying in %ss (failure #%d)",
                sleep_for, consecutive_failures,
            )
        else:
            consecutive_failures = 0
            sleep_for = interval

        try:
            await asyncio.sleep(sleep_for)
        except asyncio.CancelledError:
            return
