"""In-process "Scores Working Set" (SWS) cache for the economics service.

The ``langfuse_scores`` Postgres mirror is queried per-request by hot endpoints
with raw SQL (slow, unscoped, no cache). This module holds a compact copy of the
score data in memory and serves it as lock-free in-memory lookups.

Design pillars
--------------

* **Atomic swap** — the service is single-process, single asyncio event loop, so
  a module-level ``dict`` reassignment is an atomic, lock-free swap. Rebuilds
  construct a *new* dict and reassign ``_SWS`` in one statement; readers never see
  a half-built structure.
* **None means fall back to PG** — every serve function returns ``None`` when the
  cache cannot answer authoritatively (disabled, not built, overflowed, or stale).
  Callers interpret ``None`` as "use the existing Postgres mirror path". A built &
  fresh cache with a zero-row window returns ``{}`` / ``set()`` (a real answer).
* **Timestamp-window correctness** — serve functions filter by the score's own
  TIMESTAMP (request-time semantics), never the build/sync time. Results are
  therefore correct regardless of when the last sync ran.
"""
from __future__ import annotations

import asyncio
import bisect
import logging
import os
import time
from datetime import datetime, timezone

import sqlalchemy as sa

log = logging.getLogger(__name__)


# --- Config (env) ----------------------------------------------------------

_TRUTHY = {"1", "true", "yes"}

_DEFAULT_HORIZON_DAYS = 90
_DEFAULT_MAX_ROWS = 500_000
_DEFAULT_FRESH_TTL_SECONDS = 172_800  # 2 x 24h


def enabled() -> bool:
    """True only when ``ECONOMICS_SCORES_CACHE`` is in {1,true,yes} (case-insensitive)."""
    return os.environ.get("ECONOMICS_SCORES_CACHE", "").strip().lower() in _TRUTHY


def horizon_days() -> int:
    """Public: the number of days of score history the working set covers.

    Callers use this to avoid treating the cache as authoritative for a window
    wider than it holds (which would silently under-return); such windows must
    fall through to the Postgres mirror / live Langfuse instead.
    """
    return _horizon_days()


def _horizon_days() -> int:
    try:
        return int(os.environ.get("ECONOMICS_SCORES_CACHE_HORIZON_DAYS", _DEFAULT_HORIZON_DAYS))
    except (TypeError, ValueError):
        return _DEFAULT_HORIZON_DAYS


def _max_rows() -> int:
    try:
        return int(os.environ.get("ECONOMICS_SCORES_CACHE_MAX_ROWS", _DEFAULT_MAX_ROWS))
    except (TypeError, ValueError):
        return _DEFAULT_MAX_ROWS


def _fresh_ttl_seconds() -> float:
    try:
        return float(os.environ.get("ECONOMICS_SCORES_FRESH_TTL_SECONDS", _DEFAULT_FRESH_TTL_SECONDS))
    except (TypeError, ValueError):
        return float(_DEFAULT_FRESH_TTL_SECONDS)


# --- Module state (atomic-swap pattern) -----------------------------------

# A single module-level reference, rebuilt by reassignment in one statement.
_SWS: dict | None = None

# Single-flight guard so concurrent rebuilds don't duplicate work.
_REBUILD_LOCK = asyncio.Lock()

# Simple counters for observability.
_COUNTERS: dict[str, float] = {
    "builds": 0,
    "build_ms": 0.0,
    "rows": 0,
    "hits": 0,
    "misses": 0,
    "fallbacks": 0,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_stale(sws: dict) -> bool:
    built_at = sws.get("built_at")
    if not isinstance(built_at, datetime):
        return True
    if built_at.tzinfo is None:
        built_at = built_at.replace(tzinfo=timezone.utc)
    age = (_utc_now() - built_at).total_seconds()
    return age > _fresh_ttl_seconds()


# --- Async build (called at the end of an in-process sync) -----------------

async def rebuild_from_mirror(session, generation: str | None = None) -> dict:
    """Rebuild the working set from the ``langfuse_scores`` mirror.

    ``session`` is an AsyncSession (as in read_model_metrics.py). ``generation`` is
    the ``metrics_sync_state.last_success_at`` iso passed in for observability.

    Returns a small stats dict describing the outcome. On any error the previous
    (good) ``_SWS`` is left intact — a failed rebuild never nulls a working cache.
    """
    global _SWS

    if not enabled():
        _SWS = None
        return {"enabled": False}

    # Single-flight: if a rebuild is already running, skip (the running one wins).
    if _REBUILD_LOCK.locked():
        return {"enabled": True, "skipped": True}

    async with _REBUILD_LOCK:
        try:
            horizon_days = _horizon_days()
            from_dt = _utc_now() - _td_days(horizon_days)
            params = {"from_dt": from_dt}
            t0 = time.perf_counter()
            rows = (await session.execute(sa.text(
                """
                SELECT name, trace_id, value, EXTRACT(EPOCH FROM timestamp) AS ts
                FROM langfuse_scores
                WHERE name IN ('outcome', 'guardrail_breach')
                  AND timestamp >= :from_dt
                  AND trace_id IS NOT NULL
                """
            ), params)).mappings().all()

            n = len(rows)
            max_rows = _max_rows()
            if n > max_rows:
                # A too-large rebuild is not an *incorrect* result -- it's merely
                # unbuildable this cycle. Preserve any prior good working set (as
                # the exception path does) instead of evicting it, so a transient
                # spike over the ceiling doesn't nuke a cache that was serving fine.
                log.warning(
                    "scores_cache: overflow rows=%d > max_rows=%d; keeping previous "
                    "cache (serving continues from prior generation or PG)", n, max_rows,
                )
                return {"enabled": True, "overflow": True, "rows": n}

            outcome: list[tuple[float, str, float]] = []
            guardrail: list[tuple[float, str]] = []
            for r in rows:
                name = r["name"]
                ts = r["ts"]
                trace_id = r["trace_id"]
                if ts is None or trace_id is None:
                    continue
                ts = float(ts)
                if name == "outcome":
                    value = r["value"]
                    if value is None:
                        continue
                    outcome.append((ts, trace_id, float(value)))
                elif name == "guardrail_breach":
                    guardrail.append((ts, trace_id))

            outcome.sort(key=lambda x: x[0])
            guardrail.sort(key=lambda x: x[0])
            # Precompute the sorted timestamp keys ONCE at build time so serve
            # calls do a pure bisect (O(log n)) instead of rebuilding an O(n) key
            # list on every request (which would negate bisect at the row ceiling).
            outcome_keys = [row[0] for row in outcome]
            guardrail_keys = [row[0] for row in guardrail]

            new_sws = {
                "outcome": outcome,
                "outcome_keys": outcome_keys,
                "guardrail": guardrail,
                "guardrail_keys": guardrail_keys,
                "built_at": _utc_now(),
                "generation": generation,
                "rows": n,
            }
            build_ms = (time.perf_counter() - t0) * 1000.0

            # Atomic swap — single statement reassignment.
            _SWS = new_sws

            _COUNTERS["builds"] += 1
            _COUNTERS["build_ms"] = build_ms
            _COUNTERS["rows"] = n

            return {
                "enabled": True,
                "rows": n,
                "outcome_n": len(outcome),
                "guardrail_n": len(guardrail),
                "build_ms": build_ms,
                "generation": generation,
            }
        except Exception as exc:  # noqa: BLE001 — leave previous _SWS intact on failure
            log.warning("scores_cache: rebuild failed, keeping previous cache: %s", exc)
            return {"error": str(exc)}


def _td_days(days: int):
    from datetime import timedelta

    return timedelta(days=days)


# --- Sync serve functions (in-memory; None => fall back to PG) --------------

def _servable() -> dict | None:
    """Return the working set only if it can authoritatively answer, else None."""
    if not enabled():
        return None
    sws = _SWS
    if sws is None:
        return None
    if _is_stale(sws):
        return None
    return sws


def outcome_scores(from_dt, to_dt, threshold: float = 0.7) -> dict[str, float] | None:
    """In-memory equivalent of the outcome-scores mirror query.

    Returns ``{trace_id: value}`` for passing outcome scores whose TIMESTAMP falls
    in the half-open ``[from_dt, to_dt)`` window, or ``None`` to signal fall back to
    the Postgres mirror path.
    """
    sws = _servable()
    if sws is None:
        _COUNTERS["fallbacks"] += 1
        _COUNTERS["misses"] += 1
        return None

    lo = _to_epoch(from_dt)
    hi = _to_epoch(to_dt)
    data = sws["outcome"]
    keys = sws.get("outcome_keys")
    if keys is None:  # defensive: a hand-built SWS without precomputed keys
        keys = [row[0] for row in data]
    start = bisect.bisect_left(keys, lo)
    end = bisect.bisect_left(keys, hi)  # half-open: ts < hi
    result = {
        trace_id: value
        for _ts, trace_id, value in data[start:end]
        if value >= threshold
    }
    _COUNTERS["hits"] += 1
    return result


def guardrail_breaches(from_dt, to_dt) -> set[str] | None:
    """In-memory equivalent of the guardrail-breach mirror query.

    Returns the ``set(trace_id)`` with a guardrail_breach score whose TIMESTAMP
    falls in the half-open ``[from_dt, to_dt)`` window, or ``None`` to signal fall
    back to the Postgres mirror path.
    """
    sws = _servable()
    if sws is None:
        _COUNTERS["fallbacks"] += 1
        _COUNTERS["misses"] += 1
        return None

    lo = _to_epoch(from_dt)
    hi = _to_epoch(to_dt)
    data = sws["guardrail"]
    keys = sws.get("guardrail_keys")
    if keys is None:  # defensive: a hand-built SWS without precomputed keys
        keys = [row[0] for row in data]
    start = bisect.bisect_left(keys, lo)
    end = bisect.bisect_left(keys, hi)  # half-open: ts < hi
    result = {trace_id for _ts, trace_id in data[start:end]}
    _COUNTERS["hits"] += 1
    return result


def _to_epoch(dt) -> float:
    """Convert a datetime (or epoch-like number) to an epoch float (UTC)."""
    if isinstance(dt, (int, float)):
        return float(dt)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


# --- Introspection ---------------------------------------------------------

def is_ready() -> bool:
    """Enabled AND a working set is built AND it is fresh (not stale)."""
    if not enabled():
        return False
    sws = _SWS
    if sws is None:
        return False
    return not _is_stale(sws)


def built_at() -> "datetime | None":
    """UTC build time of the current working set, or None when not built.

    Callers compare this against the ingestion checkpoint cutoff to detect a
    working set that predates a DB clear (it serves by score timestamp, so it
    would otherwise keep returning pre-clear scores) and bypass it.
    """
    sws = _SWS
    if not isinstance(sws, dict):
        return None
    ba = sws.get("built_at")
    if isinstance(ba, datetime):
        return ba if ba.tzinfo is not None else ba.replace(tzinfo=timezone.utc)
    return None


def invalidate() -> None:
    """Drop the in-process working set so the next read falls through to Postgres.

    Called when an ingestion checkpoint advances (e.g. after a manual DB clear) so
    a stale, pre-clear working set is not served."""
    global _SWS
    _SWS = None


def stats() -> dict:
    sws = _SWS
    built_at = None
    generation = None
    rows = 0
    outcome_n = 0
    guardrail_n = 0
    if isinstance(sws, dict):
        ba = sws.get("built_at")
        built_at = ba.isoformat() if isinstance(ba, datetime) else None
        generation = sws.get("generation")
        rows = sws.get("rows", 0)
        outcome_n = len(sws.get("outcome", []))
        guardrail_n = len(sws.get("guardrail", []))
    return {
        "enabled": enabled(),
        "ready": is_ready(),
        "built_at": built_at,
        "generation": generation,
        "rows": rows,
        "outcome_n": outcome_n,
        "guardrail_n": guardrail_n,
        "builds": int(_COUNTERS["builds"]),
        "build_ms": _COUNTERS["build_ms"],
        "hits": int(_COUNTERS["hits"]),
        "misses": int(_COUNTERS["misses"]),
        "fallbacks": int(_COUNTERS["fallbacks"]),
        "horizon_days": _horizon_days(),
        "max_rows": _max_rows(),
    }


def clear() -> None:
    """Test helper: null the working set and reset counters."""
    global _SWS
    _SWS = None
    _COUNTERS.update({
        "builds": 0,
        "build_ms": 0.0,
        "rows": 0,
        "hits": 0,
        "misses": 0,
        "fallbacks": 0,
    })
