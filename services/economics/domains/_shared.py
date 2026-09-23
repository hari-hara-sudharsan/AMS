"""Cross-domain helpers for the economics metric endpoints.

Split out of the 3,484-line routers/metrics.py (ADR-0010 Phase 2). Everything
here is used by two or more domains, or is the cache seam itself.

NOTE: ``get_cached`` / ``upsert_cache`` are imported here and referenced by
``cached_metric`` through this module's globals, so this module is the patch
target in tests (was ``routers.metrics``).
"""

from __future__ import annotations

import asyncio
import functools
import logging

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.exc import TimeoutError as SAPoolTimeoutError

import database
import ingest_checkpoint
from cache import CACHE_TTL_SECONDS, derive_window, get_cached, upsert_cache


logger = logging.getLogger(__name__)

# Server-side connection exhaustion surfaces as the raw asyncpg error from the
# pool's connection creator (not a SQLAlchemy pool timeout). Optional import so
# tests without asyncpg installed still load the module.
try:  # pragma: no cover - import guard
    from asyncpg.exceptions import TooManyConnectionsError as _PGTooManyConnections
    _CONN_EXHAUSTED_ERRORS: tuple[type[Exception], ...] = (_PGTooManyConnections,)
except Exception:  # noqa: BLE001
    _CONN_EXHAUSTED_ERRORS = ()

# Exceptions where the DB is unavailable/overloaded and stale cache is the
# correct degradation for read-only metric endpoints.
_SERVE_STALE_ERRORS: tuple[type[Exception], ...] = (SAPoolTimeoutError, *_CONN_EXHAUSTED_ERRORS)

def cached_metric(endpoint: str, response_cls):
    """Decorator: add serve-stale Postgres caching to a metric endpoint.

    The wrapped handler must accept keyword args including ``project``,
    ``from_ts``, ``to_ts`` and optionally ``feature``. FastAPI always invokes
    endpoints with keyword arguments, so capturing ``**kwargs`` and forwarding
    them is safe; ``functools.wraps`` preserves the handler signature so
    FastAPI still parses/validates query params correctly.

    Cache key = (project, feature or "", endpoint, window-bucket). Behaviour
    mirrors the hand-rolled cache on cost-per-task/trend/etc.:
      * fresh hit (<CACHE_TTL_SECONDS) -> return cached, skip Langfuse entirely
      * stale hit (>=TTL)              -> return stale now, refresh in background
      * miss                           -> compute synchronously, then store
    Any cache/DB error degrades gracefully to a direct compute (never 500s).
    """
    def decorator(fn):
        @functools.wraps(fn)
        async def wrapper(**kwargs):
            project = kwargs.get("project")
            feat_key = kwargs.get("feature") or ""
            # Include discriminating per-request params in the cache key so that
            # requests with different thresholds map to distinct cache rows
            # instead of colliding on (project, feature, endpoint, window).
            endpoint_key = endpoint
            if kwargs.get("outcome_threshold") is not None:
                endpoint_key += f":ot={kwargs['outcome_threshold']}"
            if kwargs.get("tail_ratio_threshold") is not None:
                endpoint_key += f":trt={kwargs['tail_ratio_threshold']}"
            try:
                window = derive_window(
                    _parse_ts(kwargs["from_ts"], "from"),
                    _parse_ts(kwargs["to_ts"], "to"),
                )
            except Exception:
                # Bad/absent timestamps: let the handler raise the real error.
                return await fn(**kwargs)

            try:
                payload, age = await get_cached(project, feat_key, endpoint_key, window)
            except Exception:
                payload, age = None, None

            if payload is not None and age is not None:
                if age < CACHE_TTL_SECONDS:
                    try:
                        return response_cls(**payload)
                    except Exception:
                        pass  # schema drift -> fall through to recompute
                else:
                    async def _refresh(_kw=kwargs):
                        try:
                            resp = await fn(**_kw)
                            await upsert_cache(
                                project, feat_key, endpoint_key, window,
                                resp.model_dump(mode="json"),
                            )
                        except Exception as exc:
                            logger.warning(
                                "bg refresh %s(%s/%s/%s): %s",
                                endpoint_key, project, feat_key, window, exc,
                            )
                    _register_bg_task(asyncio.create_task(_refresh()))
                    try:
                        return response_cls(**payload)
                    except Exception:
                        pass

            try:
                resp = await fn(**kwargs)
            except _SERVE_STALE_ERRORS as exc:
                # Serving pool checkout timed out (contention during a heavy
                # cycle) OR the shared Postgres itself is out of slots
                # (TooManyConnections — observed live on the ~50-conn Azure
                # server). Treat both like the serve-stale path: if we captured
                # any cached payload, return it instead of 500ing the dashboard.
                if payload is not None:
                    logger.warning(
                        "db unavailable on %s(%s/%s/%s): %s — serving stale cache",
                        endpoint_key, project, feat_key, window, exc,
                    )
                    try:
                        return response_cls(**payload)
                    except Exception:  # noqa: BLE001
                        pass
                raise
            try:
                await upsert_cache(
                    project, feat_key, endpoint_key, window,
                    resp.model_dump(mode="json"),
                )
            except Exception as exc:
                logger.debug("cache store %s failed: %s", endpoint_key, exc)
            return resp
        return wrapper
    return decorator

# ---------------------------------------------------------------------------
# Background-refresh task registry
# Strong references to in-flight background tasks prevent them from being
# garbage-collected before they complete.
# ---------------------------------------------------------------------------
_bg_tasks: set[asyncio.Task] = set()

_STALE_REFRESH_DEFER_SECONDS = 0.05

def _register_bg_task(task: asyncio.Task) -> None:
    """Track a background task; discard from registry when done."""
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)

async def _defer_stale_refresh() -> None:
    """Yield stale responses before starting refresh work."""
    await asyncio.sleep(_STALE_REFRESH_DEFER_SECONDS)

def _parse_ts(ts_str: str, param_name: str) -> datetime:
    """Parse ISO 8601 datetime string to timezone-aware datetime.

    Raises HTTP 422 (via HTTPException) if parsing fails.
    FastAPI will return 422 for missing params automatically;
    this handles malformed values.
    """
    try:
        dt = datetime.fromisoformat(ts_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid datetime for '{param_name}': {ts_str!r}. Use ISO 8601 format.",
        ) from exc

async def get_ingest_checkpoint() -> dict:
    """View the current ingestion cutoff (the floor below which syncs will not re-ingest data)."""
    import ingest_checkpoint
    import database

    try:
        maker = database.get_session_maker()
        if maker is None:
            return {"error": "no database"}
        async with maker() as session:
            return await ingest_checkpoint.checkpoint_status(session)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}

_model_usage_cache: dict[tuple, tuple[float, datetime, dict]] = {}

def _prev_window(from_dt: datetime, to_dt: datetime) -> tuple[datetime, datetime]:
    """Equal-length window immediately preceding [from_dt, to_dt)."""
    length = to_dt - from_dt
    return from_dt - length, from_dt

# Bound on concurrent per-project computes inside a /batch fan-out, so a request
# for many projects can't exhaust the shared Postgres pool / Langfuse budget.
# Matches the serving pool_size (3): more in-flight DB work than pool slots just
# queues on checkout and, under a slot-capped server, forces overflow conn churn.
_BATCH_CONCURRENCY = 3

def _split_projects(projects: str) -> list[str]:
    """Parse ``?projects=p1,p2,p3`` into a de-duplicated, order-preserving list."""
    return list(dict.fromkeys(p.strip() for p in projects.split(",") if p.strip()))

async def _batch_metric(projects: str, from_ts: str, to_ts: str, single) -> dict:
    """Fan a single-project metric ``single(project)`` coroutine factory across
    ``projects`` concurrently (bounded), returning the batch envelope.

    Partial success: a project whose compute raises lands in ``errors``; the rest
    still populate ``results``. Shape matches the contract the dashboard batches
    against: ``{"window", "results": {project: payload}, "errors": {project: msg}}``.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    window = derive_window(from_dt, to_dt)
    keys = _split_projects(projects)

    sem = asyncio.Semaphore(_BATCH_CONCURRENCY)
    results: dict[str, object] = {}
    errors: dict[str, str] = {}

    async def _one(project: str) -> None:
        async with sem:
            try:
                results[project] = await single(project)
            except Exception as exc:  # noqa: BLE001 -- partial success by design
                errors[project] = str(exc)

    await asyncio.gather(*(_one(p) for p in keys))
    return {"window": window, "results": results, "errors": errors}
