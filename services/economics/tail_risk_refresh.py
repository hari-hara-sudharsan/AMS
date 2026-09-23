"""Background refresh for Tail Risk page runaway- and retry-session cache entries.

Two entry points use this:
  - the 2-hour background loop started in main.py lifespan
  - the manual POST /metrics/tail-risk-sync endpoint

Both run the same refresh_all_tail_risk() cycle: for every project × window
combination, compute runaway and retry sessions from Langfuse and write the results into
economics_metrics_cache (same table as @cached_metric). Retired P99, cost
multiplier, and hard-cap metrics are deliberately not refreshed here.

The loop intentionally starts after an initial delay equal to the refresh
interval (default 2h), so service restarts do not trigger a Langfuse fetch.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from langfuse.api import AsyncLangfuseAPI

logger = logging.getLogger(__name__)

# Windows to cache — must match the window buckets derive_window() produces.
_REFRESH_WINDOWS = ("24h", "7d", "30d", "90d")

# Window → (from_ts, to_ts) offset helpers
_WINDOW_OFFSETS: dict[str, int] = {
    "24h": 86_400,
    "7d": 7 * 86_400,
    "30d": 30 * 86_400,
    "90d": 90 * 86_400,
}

# In-process status dict for GET /metrics/tail-risk-sync-status.
_last_status: dict[str, Any] = {
    "last_run_at": None,
    "snapshots_written": None,
    "duration_ms": None,
    "error": None,
    "is_running": False,
}

# Guard against concurrent manual triggers.
_is_running: bool = False


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_last_status() -> dict[str, Any]:
    return {**_last_status, "is_running": _is_running}


def get_is_running() -> bool:
    return _is_running


def _window_timestamps(window: str) -> tuple[str, str]:
    """Return (from_ts, to_ts) ISO strings for the given window label."""
    now = _utc_now()
    offset = _WINDOW_OFFSETS.get(window, 7 * 86_400)
    from_dt = now.replace(microsecond=0) - timedelta(seconds=offset)
    return from_dt.isoformat(), now.replace(microsecond=0).isoformat()


async def _refresh_one(
    client: AsyncLangfuseAPI,
    project: str,
    window: str,
    sem: asyncio.Semaphore,
) -> int:
    """Compute and cache runaway and retry sessions for one project/window pair.

    Returns the number of cache entries written (0 to 2).
    """
    # Import here to avoid circular imports at module load time.
    from cache import derive_window, upsert_cache  # noqa: PLC0415
    from routers.metrics import _compute_retry_sessions, _compute_runaway_sessions  # noqa: PLC0415
    from read_model import parse_window  # noqa: PLC0415

    from_ts, to_ts = _window_timestamps(window)
    _, from_dt, to_dt = parse_window(window)
    window_bucket = derive_window(from_dt, to_dt)
    feat_key = ""

    written = 0
    async with sem:
        try:
            rw = await _compute_runaway_sessions(client, project, feat_key or None, from_ts, to_ts, limit=50)
            await upsert_cache(project, feat_key, "runaway-sessions-v2", window_bucket, rw.model_dump(mode="json"))
            written += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("runaway-sessions refresh failed for %s/%s: %s", project, window, exc)

        try:
            rs = await _compute_retry_sessions(client, project, feat_key or None, from_ts, to_ts, limit=200)
            await upsert_cache(project, feat_key, "retry-sessions", window_bucket, rs.model_dump(mode="json"))
            written += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("retry-sessions refresh failed for %s/%s: %s", project, window, exc)

    return written


async def refresh_all_tail_risk(client: AsyncLangfuseAPI) -> dict[str, Any]:
    """One full refresh cycle: compute and cache for all projects × windows.

    Fetches the known project list from llm_call_facts, then fans out
    concurrently bounded by TAIL_RISK_REFRESH_CONCURRENCY (default 2).
    Returns a status dict consumed by the POST /metrics/tail-risk-sync endpoint.
    """
    global _is_running  # noqa: PLW0603
    import database  # noqa: PLC0415
    import sqlalchemy as sa  # noqa: PLC0415

    _is_running = True
    _last_status["is_running"] = True
    started = _utc_now()
    try:
        # Fetch project list from llm_call_facts (same as refresh.py list_refresh_targets).
        # Uses the BACKGROUND engine so this refresh cycle never consumes serving slots.
        projects: list[str] = []
        maker = database.get_bg_session_maker()
        if maker is not None:
            try:
                async with maker() as session:
                    result = await session.execute(
                        sa.text(
                            "SELECT DISTINCT project_key FROM llm_call_facts "
                            "WHERE project_key IS NOT NULL AND project_key <> ''"
                        )
                    )
                    projects = sorted({row[0] for row in result.fetchall() if row[0]})
            except Exception as exc:  # noqa: BLE001
                logger.warning("tail_risk_refresh: could not fetch project list: %s", exc)

        if not projects:
            logger.warning("tail_risk_refresh: no projects found — skipping cycle")
            status: dict[str, Any] = {
                "last_run_at": _utc_now().isoformat(),
                "snapshots_written": 0,
                "duration_ms": 0,
                "error": "no projects found",
                "is_running": False,
            }
            _last_status.update(status)
            return status

        # Warm the aggregate view too, so the default All Projects page is instant.
        projects.append("all")

        concurrency = max(1, int(os.environ.get("TAIL_RISK_REFRESH_CONCURRENCY", "2")))
        sem = asyncio.Semaphore(concurrency)

        jobs = [(p, w) for p in projects for w in _REFRESH_WINDOWS]
        results = await asyncio.gather(
            *(_refresh_one(client, p, w, sem) for p, w in jobs),
            return_exceptions=True,
        )

        snapshots_written = sum(r for r in results if isinstance(r, int))
        duration_ms = round((_utc_now() - started).total_seconds() * 1000, 1)

        status = {
            "last_run_at": _utc_now().isoformat(),
            "projects": len(projects),
            "windows": len(_REFRESH_WINDOWS),
            "snapshots_written": snapshots_written,
            "duration_ms": duration_ms,
            "error": None,
            "is_running": False,
        }
        _last_status.update(status)
        logger.info("tail-risk refresh cycle ok: %s", status)
        return status
    except Exception:
        _last_status["error"] = "refresh failed"
        raise
    finally:
        _is_running = False
        _last_status["is_running"] = False


async def tail_risk_refresh_loop(client: AsyncLangfuseAPI) -> None:
    """Background loop: refresh tail-risk cache every TAIL_RISK_REFRESH_INTERVAL_SECONDS.

    Intentionally starts after an initial delay equal to the interval (default 2h)
    so service restarts do not trigger an immediate Langfuse fetch.

    Controlled by env:
      TAIL_RISK_REFRESH_ENABLED        checked by main.py before starting this
      TAIL_RISK_REFRESH_INTERVAL_SECONDS  default 7200 (2h)
      TAIL_RISK_REFRESH_TIMEOUT_SECONDS   default 150 (per-cycle hard cap)
    """
    interval = int(os.environ.get("TAIL_RISK_REFRESH_INTERVAL_SECONDS", "7200"))
    timeout = int(os.environ.get("TAIL_RISK_REFRESH_TIMEOUT_SECONDS", "300"))

    # Sleep first — loop fires after the first full interval, not at startup.
    try:
        await asyncio.sleep(interval)
    except asyncio.CancelledError:
        return

    while True:
        try:
            status = await asyncio.wait_for(refresh_all_tail_risk(client), timeout=timeout)
            logger.info("tail-risk refresh loop: cycle ok — %s snapshots in %sms", status["snapshots_written"], status["duration_ms"])
        except asyncio.CancelledError:
            logger.info("tail-risk refresh loop cancelled")
            return
        except asyncio.TimeoutError:
            _last_status.update({"error": f"refresh timed out after {timeout}s", "last_run_at": _utc_now().isoformat()})
            logger.warning("tail-risk refresh cycle timed out after %ss", timeout)
        except Exception as exc:  # noqa: BLE001
            _last_status.update({"error": str(exc), "last_run_at": _utc_now().isoformat()})
            logger.warning("tail-risk refresh cycle failed: %s", exc)

        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return
