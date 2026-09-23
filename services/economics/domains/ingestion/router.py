"""Ingestion and ops: sync triggers, refresh status, checkpoints, cache/pool diagnostics.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /cached-batch
  GET /_cache-stats
  GET /_pool-stats
  POST /ingest-checkpoint
  POST /sync
  GET /refresh-status
  POST /tail-risk-sync
  GET /tail-risk-sync-status
  GET /known-projects
"""

from __future__ import annotations

import asyncio
import os
import time

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Response
from langfuse.api import AsyncLangfuseAPI

import database
import ingest_checkpoint
from cache import derive_window, get_cached_batch
from main import get_langfuse

from domains._shared import _model_usage_cache, _parse_ts


router = APIRouter()

@router.get("/cached-batch")
async def get_cached_batch_endpoint(
    projects: str,
    endpoints: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
) -> dict:
    """Return many cached metric payloads in ONE response (warm fast-path).

    ``projects`` and ``endpoints`` are comma-separated. Only fresh (<TTL)
    cached rows are returned, keyed ``"project|endpoint"``. Missing/stale combos
    are simply absent so the dashboard falls back to per-item fetches (which
    warm the cache). Collapses the "All Projects" overview fan-out
    (N projects x M endpoints round-trips) into a single query.
    """
    window = derive_window(_parse_ts(from_ts, "from"), _parse_ts(to_ts, "to"))
    proj_list = [p for p in (projects or "").split(",") if p]
    ep_list = [e for e in (endpoints or "").split(",") if e]
    data = await get_cached_batch(proj_list, ep_list, window)
    return {
        "window": window,
        "results": {f"{proj}|{ep}": payload for (proj, ep), payload in data.items()},
    }

@router.get("/_cache-stats")
async def get_cache_stats() -> dict:
    """Read-only debug endpoint exposing cache observability.

    Returns the in-process scores-cache stats, the L4 metric-cache TTL, and the
    overview cache TTL. Wrapped in try/except so it never 500s — on partial
    failure it returns whatever could be collected plus an ``errors`` list.
    """
    import cache
    import scores_cache

    out: dict = {}
    errors: list[str] = []

    try:
        out["scores_cache"] = scores_cache.stats()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"scores_cache: {exc}")
        out["scores_cache"] = {"enabled": False, "error": str(exc)}

    try:
        out["l4_ttl_seconds"] = cache.CACHE_TTL_SECONDS
    except Exception as exc:  # noqa: BLE001
        errors.append(f"l4_ttl_seconds: {exc}")

    try:
        import read_model
        out["overview_cache_ttl_seconds"] = read_model.OVERVIEW_CACHE_TTL_SECONDS
    except Exception as exc:  # noqa: BLE001
        errors.append(f"overview_cache_ttl_seconds: {exc}")

    try:
        import mirror_retention
        import database
        maker = database.get_session_maker()
        if maker is not None:
            async with maker() as session:
                out["mirror"] = await mirror_retention.mirror_stats(session)
        else:
            out["mirror"] = {"error": "no database"}
    except Exception as exc:  # noqa: BLE001
        errors.append(f"mirror: {exc}")

    if errors:
        out["errors"] = errors
    return out

@router.get("/_pool-stats")
async def get_pool_stats() -> dict:
    """Read-only debug endpoint exposing DB connection-pool observability.

    Reports ``{size, checked_out, overflow, timeout}`` for the serving and
    background engines, or ``{"enabled": false}`` when no engine exists
    (passthrough / no DATABASE_URL). Never 500s.
    """
    try:
        return database.pool_stats()
    except Exception as exc:  # noqa: BLE001
        return {"enabled": False, "error": str(exc)}

@router.post("/ingest-checkpoint")
async def set_ingest_checkpoint(body: dict | None = Body(default=None)) -> dict:
    """Set the ingestion cutoff floor. Accepts an optional JSON body
    ``{ "cutoff_ts": "<ISO-8601>"?, "reason": "<str>"? }``; when ``cutoff_ts`` is
    omitted the checkpoint is stamped to now (UTC). Rejects a future cutoff (400)."""
    import ingest_checkpoint
    import database
    from datetime import datetime, timezone

    body = body or {}
    reason = body.get("reason")
    raw_ts = body.get("cutoff_ts")
    if raw_ts:
        ts = datetime.fromisoformat(str(raw_ts).strip().replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = datetime.now(timezone.utc)

    maker = database.get_session_maker()
    if maker is None:
        raise HTTPException(status_code=503, detail="Postgres read model unavailable")
    async with maker() as session:
        try:
            await ingest_checkpoint.set_ingest_cutoff(session, ts, reason=reason or "manual")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # Bust in-process caches so a manual cutoff advance is immediately
        # consistent (the L4 Postgres cache is checkpoint-filtered in get_cached;
        # the scores SWS is checkpoint-aware, but invalidate it explicitly too).
        try:
            import scores_cache
            scores_cache.invalidate()
            _model_usage_cache.clear()
        except Exception:  # noqa: BLE001
            pass
        return await ingest_checkpoint.checkpoint_status(session)

@router.post("/sync")
async def trigger_sync(
    response: Response,
    background_tasks: BackgroundTasks,
    limit: int = 1000,
    wait: bool = False,
) -> dict:
    """Manual Sync button: pull new LiteLLM spend logs into the read model and
    rebuild every overview snapshot. Same cycle the daily job runs.

    Default (``wait=false``) is async fire-and-forget (mirrors
    POST /metrics/tail-risk-sync): returns **202** ``{"status": "started"}``
    immediately and runs the cycle as a tracked background task, so a worst-case
    cycle can no longer 504 the caller. Returns **409** ``{"status":
    "already_running"}`` if a sync is already in flight. Poll
    GET /metrics/refresh-status (``is_running`` + ``last_run_at``) for completion.

    ``wait=true`` preserves the old synchronous behavior (for scripts/tests):
    runs inline and returns the full status summary, bounded by
    REFRESH_TIMEOUT_SECONDS (default 300).
    """
    maker = database.get_session_maker()
    if maker is None:
        database.create_engine()
        maker = database.get_session_maker()
    if maker is None:
        raise HTTPException(status_code=503, detail="Postgres read model unavailable")

    from refresh import refresh_all, get_is_running, run_refresh_background  # noqa: PLC0415

    if not wait:
        if get_is_running():
            response.status_code = 409
            return {"status": "already_running"}
        background_tasks.add_task(run_refresh_background, limit)
        response.status_code = 202
        return {"status": "started"}

    timeout = int(os.environ.get("REFRESH_TIMEOUT_SECONDS", "300"))

    async def _run(session):
        return await asyncio.wait_for(refresh_all(session, limit=limit), timeout=timeout)

    try:
        # run_with_session retries the whole cycle on transient connect/handshake
        # failures (WinError 121 etc.) so a slow Azure TLS handshake no longer
        # surfaces as an HTTP 500. The cycle is idempotent, so retrying is safe.
        # Runs on the BACKGROUND engine so a manual sync never starves serving reads.
        return await database.run_with_session(_run, use_bg=True)
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail=f"sync timed out after {timeout}s") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"sync failed: {exc}") from exc

@router.get("/refresh-status")
async def get_refresh_status() -> dict:
    """Report the last refresh cycle and persisted sync watermark.

    Drives the \"last synced X ago\" label next to the Sync button.
    """
    from refresh import get_last_status  # noqa: PLC0415
    status = get_last_status()

    maker = database.get_session_maker()
    if maker is not None:
        async def _load_sync_state() -> dict | None:
            from sqlalchemy import text  # noqa: PLC0415
            async with maker() as session:
                row = (await session.execute(
                    text(
                        "SELECT last_seen_start_time, last_success_at, last_error, rows_processed "
                        "FROM metrics_sync_state WHERE source = 'litellm_spend_logs'"
                    )
                )).fetchone()
            if not row:
                return None
            return {
                "last_seen_start_time": row[0].isoformat() if row[0] else None,
                "last_success_at": row[1].isoformat() if row[1] else None,
                "last_error": row[2],
                "rows_processed": row[3],
            }

        # NEVER block the status endpoint on the DB: return the in-memory status
        # immediately and only best-effort enrich it with the persisted watermark,
        # bounded to 2s. On timeout/error, flag it rather than hanging or 500ing.
        try:
            sync_state = await asyncio.wait_for(_load_sync_state(), 2.0)
            if sync_state is not None:
                status["sync_state"] = sync_state
        except Exception:  # noqa: BLE001 — includes asyncio.TimeoutError
            status["sync_state_error"] = "unavailable"
    return status

@router.post("/tail-risk-sync")
async def trigger_tail_risk_sync(
    background_tasks: BackgroundTasks,
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> dict:
    """Fire-and-forget: kick off a tail-risk/runaway-sessions cache refresh.

    Returns immediately with { status: 'started' } or { status: 'already_running' }.
    The actual Langfuse fetches run as a background task. Poll
    GET /metrics/tail-risk-sync-status for completion (is_running: false + updated
    last_run_at).
    """
    from tail_risk_refresh import get_is_running, refresh_all_tail_risk  # noqa: PLC0415
    if get_is_running():
        return {"status": "already_running"}
    background_tasks.add_task(refresh_all_tail_risk, client)
    return {"status": "started"}

@router.get("/tail-risk-sync-status")
async def get_tail_risk_sync_status() -> dict:
    """Report the last tail-risk refresh cycle for the Sync button status label."""
    from tail_risk_refresh import get_last_status  # noqa: PLC0415
    return get_last_status()

# known-projects is on the dashboard hot path (the project picker, fetched on
# every page load). The query is a GROUP BY over llm_call_facts, so we (a) bound
# it to a recent window using the (project_key, start_time DESC) index instead of
# scanning the whole table, and (b) cache the result in-process for a short TTL so
# repeated page loads don't each pay an Azure-Postgres round-trip.
_KNOWN_PROJECTS_TTL_SECONDS = float(os.environ.get("KNOWN_PROJECTS_TTL_SECONDS", "60"))

_KNOWN_PROJECTS_WINDOW_DAYS = int(os.environ.get("KNOWN_PROJECTS_WINDOW_DAYS", "90"))

_known_projects_cache: dict[str, object] = {"expires": 0.0, "projects": []}

@router.get("/known-projects")
async def get_known_projects() -> dict:
    """Distinct project keys that appear in recent real traffic (llm_call_facts).

    The dashboard project picker unions this with the registered ``projects``
    table so projects that are sending traffic (e.g. a brand-new ``aep-demo``)
    show up immediately, instead of only the manually-registered demo projects.
    Excludes the empty key and the synthetic 'all' aggregate.

    Cached in-process for KNOWN_PROJECTS_TTL_SECONDS and bounded to the last
    KNOWN_PROJECTS_WINDOW_DAYS days (uses the project_key/start_time index).
    """
    if _known_projects_cache["expires"] > time.monotonic():  # type: ignore[operator]
        # Drop the cache if it was built before the ingestion cutoff advanced
        # (e.g. a DB clear), so the project picker never shows a stale project.
        _kp_cutoff = ingest_checkpoint.get_cached_cutoff()
        _kp_built = _known_projects_cache.get("built_at")
        if _kp_cutoff is None or (isinstance(_kp_built, datetime) and _kp_built >= _kp_cutoff):
            return {"projects": list(_known_projects_cache["projects"])}  # type: ignore[arg-type]

    maker = database.get_session_maker()
    if maker is None:
        database.create_engine()
        maker = database.get_session_maker()
    if maker is None:
        return {"projects": []}
    try:
        from sqlalchemy import text  # noqa: PLC0415
        # Floor the rolling window start to the ingestion checkpoint so the project
        # picker never shows a project whose only traffic predates a DB clear.
        window_start = datetime.now(timezone.utc) - timedelta(days=_KNOWN_PROJECTS_WINDOW_DAYS)
        async with maker() as session:
            window_start = await ingest_checkpoint.floor_dt(session, window_start)
            rows = (await session.execute(
                text(
                    "SELECT project_key, COUNT(*) AS n FROM llm_call_facts "
                    "WHERE project_key IS NOT NULL AND project_key <> '' "
                    "AND project_key <> 'all' "
                    "AND start_time >= :from_dt "
                    "GROUP BY project_key ORDER BY n DESC"
                ),
                {"from_dt": window_start},
            )).fetchall()
        projects = [r[0] for r in rows]
        _known_projects_cache["projects"] = projects
        _known_projects_cache["expires"] = time.monotonic() + _KNOWN_PROJECTS_TTL_SECONDS
        _known_projects_cache["built_at"] = datetime.now(timezone.utc)
        return {"projects": projects}
    except Exception as exc:  # noqa: BLE001
        return {"projects": [], "error": str(exc)}
