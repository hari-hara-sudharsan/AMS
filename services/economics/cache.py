"""Postgres-backed persistent metrics cache for the AEP Economics Service.

Replaces the ephemeral in-process TTLCache with a Postgres table that
survives process restarts and is shared across workers.

Cache table: economics_metrics_cache
  Columns:
    project     TEXT NOT NULL
    feature     TEXT NOT NULL DEFAULT ''  -- '' when no feature filter
    endpoint    TEXT NOT NULL
    window      TEXT NOT NULL             -- normalised window bucket
    payload     JSONB NOT NULL
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now()
  PK: (project, feature, endpoint, window)

Design decisions:
  - Table created idempotently via CREATE TABLE IF NOT EXISTS in the lifespan,
    rather than bootstrapping alembic in economics just for one table.
  - Window bucket normalisation prevents raw timestamp jitter (dashboard sends
    new Date() on every load) from defeating cache lookups.
  - Serve-stale: if age >= TTL, return stale immediately and schedule a
    background refresh (fire-and-forget asyncio.Task).
  - If the Postgres engine is unavailable (no DATABASE_URL), all cache
    functions degrade gracefully: get returns (None, None), upsert is a no-op.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# TTL configuration
# ---------------------------------------------------------------------------
CACHE_TTL_SECONDS: int = int(os.environ.get("ECONOMICS_CACHE_TTL", "86400"))

# Epoch floor used when there is no ingestion cutoff so the checkpoint predicate
# in get_cached/get_cached_batch is a no-op.
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _cutoff_floor(cutoff: datetime | None) -> datetime:
    """The ingestion cutoff as a comparable floor (EPOCH when there is none).

    A cached L4 row computed BEFORE the cutoff was derived from pre-clear data and
    must not be served after a DB clear / checkpoint advance; treating it as absent
    forces the endpoint to recompute from the post-cutoff mirror. This keeps the L4
    response cache consistent with the ingestion checkpoint (the same floor the
    syncs and the scores mirror honour)."""
    return cutoff if cutoff is not None else _EPOCH

# ---------------------------------------------------------------------------
# Window bucket derivation
# ---------------------------------------------------------------------------
_WINDOW_THRESHOLDS: list[tuple[int, str]] = [
    # (upper bound in seconds, bucket label)
    # Each bucket covers spans up to 1.5x its nominal duration so that minor
    # clock jitter (new Date() on every page load) does not break cache hits.
    #   24h bucket: up to 36 h  (1.5 × 24 h)
    #    7d bucket: up to ~10.5 d (1.5 × 7 d)
    #   30d bucket: up to ~45 d  (1.5 × 30 d)
    (int(1.5 * 86_400), "24h"),           # ≤ 36 h  → "24h"
    (int(1.5 * 7 * 86_400), "7d"),        # ≤ 10.5 d → "7d"
    (int(1.5 * 30 * 86_400), "30d"),      # ≤ 45 d  → "30d"
]
_WINDOW_FALLBACK = "90d"


def derive_window(from_dt: datetime, to_dt: datetime) -> str:
    """Snap the span (to_dt - from_dt) to the nearest named window bucket.

    Supported buckets: "24h", "7d", "30d", "90d".
    Any span larger than 18 days maps to "90d".

    The dashboard derives from/to from new Date() on every load so raw
    timestamps differ by milliseconds each request.  Normalising to a
    window bucket ensures cache hits across page reloads.
    """
    span_seconds = (to_dt - from_dt).total_seconds()
    for upper_bound, label in _WINDOW_THRESHOLDS:
        if span_seconds <= upper_bound:
            return label
    return _WINDOW_FALLBACK


# ---------------------------------------------------------------------------
# Table bootstrap
# ---------------------------------------------------------------------------
_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS economics_metrics_cache (
    project     TEXT        NOT NULL,
    feature     TEXT        NOT NULL DEFAULT '',
    endpoint    TEXT        NOT NULL,
    "window"    TEXT        NOT NULL,
    payload     JSONB       NOT NULL,
    computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (project, feature, endpoint, "window")
)
"""


async def ensure_cache_table() -> None:
    """Create the cache table if it does not already exist.

    Called once from the lifespan startup.  No-op if Postgres is unavailable.
    """
    import database
    maker = database.get_session_maker()
    if maker is None:
        logger.debug("ensure_cache_table: no DB session maker — skipping table creation")
        return
    try:
        async with maker() as session:
            await session.execute(__import__("sqlalchemy").text(_CREATE_TABLE_SQL))
            await session.commit()
        logger.info("economics_metrics_cache table ensured")
    except Exception as exc:
        logger.warning("ensure_cache_table: failed to create cache table: %s", exc)


# ---------------------------------------------------------------------------
# Cache read / write
# ---------------------------------------------------------------------------

async def get_cached(
    project: str,
    feature: str,
    endpoint: str,
    window: str,
) -> tuple[dict[str, Any] | None, float | None]:
    """Return (payload_dict, age_seconds) for a cached row, or (None, None).

    payload_dict is the raw JSON dict stored in the JSONB column (not a
    Pydantic model — the caller rehydrates it).
    age_seconds is the number of seconds since the row was written.
    Returns (None, None) when: no row exists, Postgres is unavailable, or
    any DB error occurs.
    """
    import database
    maker = database.get_session_maker()
    if maker is None:
        return None, None
    try:
        import sqlalchemy as sa
        import ingest_checkpoint
        sql = sa.text(
            "SELECT payload, EXTRACT(EPOCH FROM (now() - computed_at)) AS age_seconds "
            "FROM economics_metrics_cache "
            "WHERE project = :project AND feature = :feature "
            "  AND endpoint = :endpoint AND \"window\" = :window "
            "  AND computed_at >= :cutoff"
        )
        async with maker() as session:
            cutoff = await ingest_checkpoint.get_ingest_cutoff(session)
            result = await session.execute(
                sql,
                {"project": project, "feature": feature, "endpoint": endpoint,
                 "window": window, "cutoff": _cutoff_floor(cutoff)},
            )
            row = result.fetchone()
        if row is None:
            return None, None
        payload = row[0]  # asyncpg returns JSONB as a dict already
        age = float(row[1])
        return payload, age
    except Exception as exc:
        logger.warning("get_cached: DB error for %s/%s/%s/%s: %s", project, feature, endpoint, window, exc)
        return None, None


async def upsert_cache(
    project: str,
    feature: str,
    endpoint: str,
    window: str,
    payload: dict[str, Any],
) -> None:
    """Insert or update a cache row with the given payload.

    payload must already be a JSON-serialisable dict (use .model_dump(mode='json')).
    No-op if Postgres is unavailable or an error occurs.
    """
    import database
    import json as _json
    maker = database.get_session_maker()
    if maker is None:
        return
    try:
        import sqlalchemy as sa
        sql = sa.text(
            "INSERT INTO economics_metrics_cache "
            "    (project, feature, endpoint, \"window\", payload, computed_at) "
            "VALUES (:project, :feature, :endpoint, :window, CAST(:payload AS jsonb), now()) "
            "ON CONFLICT (project, feature, endpoint, \"window\") "
            "DO UPDATE SET payload = EXCLUDED.payload, computed_at = now()"
        )
        async with maker() as session:
            await session.execute(
                sql,
                {
                    "project": project,
                    "feature": feature,
                    "endpoint": endpoint,
                    "window": window,
                    "payload": _json.dumps(payload),
                },
            )
            await session.commit()
    except Exception as exc:
        logger.warning(
            "upsert_cache: DB error for %s/%s/%s/%s: %s", project, feature, endpoint, window, exc
        )


# ---------------------------------------------------------------------------
# Event-driven staleness (scores sync)
# ---------------------------------------------------------------------------
SCORE_DEPENDENT_ENDPOINTS = (
    "cost-per-outcome",
    "tail-risk",
    "runaway-sessions",
    "retry-sessions",
    "agent-guardrail-coverage",
)

# Endpoints derived directly from llm_call_facts (not langfuse_scores). Each has
# its own independent (project, feature, endpoint, window) cache row, so a
# project that only recently started getting real facts (e.g. a newly-visible
# "default" bucket) can show wildly inconsistent numbers across the dashboard:
# whichever of these was queried FIRST — before the facts synced in — cached a
# legitimately-empty result that then keeps being served as "fresh" for up to
# CACHE_TTL_SECONDS, while an endpoint queried later (after sync) shows the real
# numbers. Busting all of them together after every sync that brings in new
# rows keeps them consistent with each other.
FACTS_DEPENDENT_ENDPOINTS = (
    "cost-per-task",
    "trend",
    "cost-trend-series",
    "model-distribution",
    "token-summary",
    "cost-per-session",
    "cost-by-feature",
    "tier-auto-distribution",
    "compression-stats",
    "tag-compliance",
    "cost-histogram",
    "attribution-breakdown",
    "chargeback",
    "attribution-trend",
    "compliance",
    "agent-gate",
    "agent-roi-v2",
)


async def _force_stale(endpoints: tuple[str, ...]) -> int:
    """Force the given endpoints' cached rows into the 'stale' state so the
    existing serve-stale path recomputes them lazily. Uses UPDATE (not DELETE)
    to avoid a thundering herd — the stale row is still served instantly while
    it refreshes.

    Returns the number of rows updated. No-op / 0 if Postgres is unavailable or
    on any error.
    """
    import database
    maker = database.get_session_maker()
    if maker is None:
        return 0
    try:
        import sqlalchemy as sa
        sql = sa.text(
            "UPDATE economics_metrics_cache "
            "SET computed_at = TIMESTAMPTZ '1970-01-01 00:00:00+00' "
            "WHERE split_part(endpoint, ':', 1) IN :endpoints"
        ).bindparams(sa.bindparam("endpoints", expanding=True))
        async with maker() as session:
            result = await session.execute(sql, {"endpoints": list(endpoints)})
            await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)
    except Exception as exc:
        logger.warning("_force_stale: DB error: %s", exc)
        return 0


async def force_stale_scores_endpoints() -> int:
    """Force score-dependent cached rows stale. See `_force_stale`."""
    return await _force_stale(SCORE_DEPENDENT_ENDPOINTS)


async def force_stale_facts_endpoints() -> int:
    """Force facts-dependent cached rows stale. See `_force_stale`."""
    return await _force_stale(FACTS_DEPENDENT_ENDPOINTS)


async def get_cached_batch(
    projects: list[str],
    endpoints: list[str],
    window: str,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Fetch many fresh (<TTL) cache rows in a SINGLE query.

    Returns {(project, endpoint): payload} only for rows that exist and are
    fresher than CACHE_TTL_SECONDS. Missing/stale combos are simply absent, so
    the caller can fall back to per-item computes. Collapses the dashboard's
    "All Projects" fan-out (N projects x M endpoints round-trips) into one.
    Returns {} if Postgres is unavailable or on any error.
    """
    if not projects or not endpoints:
        return {}
    import database
    maker = database.get_session_maker()
    if maker is None:
        return {}
    try:
        import sqlalchemy as sa
        import ingest_checkpoint
        sql = sa.text(
            "SELECT project, endpoint, payload "
            "FROM economics_metrics_cache "
            "WHERE \"window\" = :window AND feature = '' "
            "  AND project IN :projects AND endpoint IN :endpoints "
            "  AND computed_at >= :cutoff "
            "  AND EXTRACT(EPOCH FROM (now() - computed_at)) < :ttl"
        ).bindparams(
            sa.bindparam("projects", expanding=True),
            sa.bindparam("endpoints", expanding=True),
        )
        async with maker() as session:
            cutoff = await ingest_checkpoint.get_ingest_cutoff(session)
            result = await session.execute(
                sql,
                {
                    "window": window,
                    "projects": list(projects),
                    "endpoints": list(endpoints),
                    "cutoff": _cutoff_floor(cutoff),
                    "ttl": CACHE_TTL_SECONDS,
                },
            )
            rows = result.fetchall()
        return {(row[0], row[1]): row[2] for row in rows}
    except Exception as exc:
        logger.warning("get_cached_batch: DB error: %s", exc)
        return {}


# ---------------------------------------------------------------------------
# Legacy compatibility shim (keeps conftest.py from crashing on import)
# ---------------------------------------------------------------------------
# The old conftest.py accessed cache.metrics_cache._store.clear() to reset
# state between tests.  The new Postgres cache has no in-process store to
# clear — the conftest is updated to patch get_cached/upsert_cache instead.
# This shim is kept so that any stray import of `cache.metrics_cache` does
# not raise AttributeError during the transition period.

class _NoopCache:
    """Placeholder so old conftest.py imports don't crash."""
    class _Store:
        def clear(self):
            pass
    _store = _Store()

    async def get(self, key: str):
        return None

    async def set(self, key: str, value, ttl: float):
        pass


metrics_cache = _NoopCache()
