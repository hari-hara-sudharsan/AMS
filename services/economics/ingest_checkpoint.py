"""Ingestion consistency checkpoint -- a lower-bound ingestion floor.

After a manual DB clear, the sync watermarks (``metrics_sync_state``) are wiped,
so the next sync would re-pull old data: the scores sync backfills ~7 days from
the Langfuse external API, and the spend sync does a full re-scan of
``LiteLLM_SpendLogs`` (its no-watermark ``WHERE`` clause is empty). This module
provides a durable CUTOFF so both syncs compute ``from = max(cutoff, ...)`` and
never ingest data with an event-time older than the cutoff.

Persistence across a clear
--------------------------
The cutoff lives in the ``ingestion_checkpoint`` table, which is DELIBERATELY
excluded from ``scripts/clear_db.py``'s truncate list. ``clear_db.py`` stamps it
to ``now()`` atomically with the TRUNCATE (single transaction), so a clear
advances the cutoff and cleared data never returns. ``ECONOMICS_INGEST_CUTOFF``
(ISO-8601) is an env backstop; the effective floor is ``max(table, env)``.

Fail-open
---------
If the table does not exist yet (pre-migration) or any read error occurs,
``get_ingest_cutoff`` returns ``None`` (no floor) so existing behavior is
preserved -- the checkpoint is strictly additive and non-breaking.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

log = logging.getLogger(__name__)

CHECKPOINT_SCOPE = "global"
_ENV_CUTOFF = "ECONOMICS_INGEST_CUTOFF"
_TTL_ENV = "ECONOMICS_INGEST_CUTOFF_TTL_SECONDS"
_DEFAULT_TTL = 30.0
# Reject a manually-set cutoff more than this far in the future (a future cutoff
# would silently block ALL ingestion). clear_db stamps now(), so it never trips.
_FUTURE_TOLERANCE_SECONDS = 60

# In-process TTL cache: the refresh loop calls sync_once up to REFRESH_MAX_BATCHES
# (50) times per cycle; without this each batch would re-read the checkpoint row.
# Single-process economics (--workers 1) makes a module-level cache safe.
_cache: tuple[float, "datetime | None"] | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        log.warning("ingest_checkpoint: invalid %s=%r (ignored)", _ENV_CUTOFF, s)
        return None


def _env_cutoff() -> datetime | None:
    return _parse_iso(os.environ.get(_ENV_CUTOFF))


def to_naive_utc(dt: datetime) -> datetime:
    """Convert a datetime to naive UTC, matching how ``LiteLLM_SpendLogs.startTime``
    is stored (naive) and how the spend query binds ``last_start``."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _as_aware_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _invalidate_cache() -> None:
    global _cache
    _cache = None


def invalidate_cache() -> None:
    """Public: drop the in-process cutoff cache so the next read reloads from the
    table. Exposed so other in-process callers (e.g. after a write elsewhere) can
    force a fresh read without waiting out the TTL."""
    _invalidate_cache()


def _ttl_seconds() -> float:
    try:
        return float(os.environ.get(_TTL_ENV, _DEFAULT_TTL))
    except (TypeError, ValueError):
        return _DEFAULT_TTL


def _prime_cache(cutoff: "datetime | None") -> None:
    """Seed the in-process cache with a known cutoff so ``get_cached_cutoff`` (and
    the cached ``get_ingest_cutoff`` fast path) return it immediately, without a DB
    round trip or a TTL wait."""
    global _cache
    _cache = (time.monotonic() + _ttl_seconds(), cutoff)


async def _read_table_cutoff(session) -> datetime | None:
    """Read the stored cutoff; fail OPEN (return None) if the table is missing
    (pre-migration) or any error occurs, so the sync is never aborted by this."""
    try:
        row = (await session.execute(
            sa.text("SELECT cutoff_ts FROM ingestion_checkpoint WHERE scope = :s"),
            {"s": CHECKPOINT_SCOPE},
        )).first()
        if row and row[0] is not None:
            return _as_aware_utc(row[0])
    except Exception as exc:  # noqa: BLE001 -- fail open (table may not exist yet)
        log.debug("ingest_checkpoint: table read failed, treating as no-floor: %s", exc)
        try:
            await session.rollback()
        except Exception:  # noqa: BLE001
            pass
    return None


async def get_ingest_cutoff(session, *, use_cache: bool = True) -> datetime | None:
    """Effective ingestion floor = ``max(table cutoff, env cutoff)`` or ``None``.

    ``None`` means "no floor" (current behavior preserved). Fails OPEN on any
    error. Cached in-process for a short TTL so the 50-batch refresh loop does not
    re-query the checkpoint per batch.
    """
    global _cache
    now = time.monotonic()
    if use_cache and _cache is not None and now < _cache[0]:
        return _cache[1]

    table = await _read_table_cutoff(session)
    env = _env_cutoff()
    candidates = [c for c in (table, env) if c is not None]
    cutoff = max(candidates) if candidates else None

    if cutoff is not None and cutoff > _utc_now():
        log.warning(
            "ingest_checkpoint: effective cutoff %s is in the FUTURE -- ingestion "
            "is blocked until wall-clock passes it", cutoff.isoformat(),
        )

    try:
        ttl = _ttl_seconds()
    except (TypeError, ValueError):
        ttl = _DEFAULT_TTL
    _cache = (now + ttl, cutoff)
    return cutoff


async def floor_dt(session, dt: "datetime | None") -> "datetime | None":
    """Raise ``dt`` to the ingestion floor: ``max(dt, cutoff)``.

    Central checkpoint helper for the read-model query paths. The ingestion
    checkpoint is a durable lower bound on servable event-time after a DB clear;
    every read-model query over ``llm_call_facts`` must floor its window start to
    it so pre-clear data never resurfaces. Semantics:

      * no cutoff        -> return ``dt`` unchanged (no floor; current behavior)
      * ``dt`` is None    -> return ``cutoff`` (an unbounded-start window is capped)
      * otherwise         -> ``max(dt, cutoff)`` (aware-UTC normalized)

    Fails OPEN (returns ``dt``) via ``get_ingest_cutoff`` on any read error.
    """
    cutoff = await get_ingest_cutoff(session)
    if cutoff is None:
        return dt
    if dt is None:
        return cutoff
    d = _as_aware_utc(dt)
    return cutoff if cutoff > d else d


async def floor_range(
    session, from_dt: "datetime | None", to_dt: "datetime | None"
) -> "tuple[datetime | None, datetime | None]":
    """Floor the window START (``from_dt``) to the ingestion cutoff, leaving
    ``to_dt`` unchanged. Convenience wrapper over :func:`floor_dt` for call-sites
    that thread both window bounds."""
    return await floor_dt(session, from_dt), to_dt


def get_cached_cutoff() -> "datetime | None":
    """Best-effort in-process cutoff WITHOUT a DB call, for sync fast-paths.

    Returns the last value read by ``get_ingest_cutoff`` while its short TTL cache
    is still warm, else ``None``. In-process caches (model-usage, known-projects)
    use this to drop entries built before the cutoff advanced (e.g. after a DB
    clear) without paying a DB round trip on every cache hit. The cutoff cache is
    refreshed by every scores serve / L4 read / sync, so it is warm on any active
    service; a cold ``None`` simply means "don't gate" -- safe because a freshly
    started process also has EMPTY in-process caches (nothing stale to serve)."""
    c = _cache
    if c is not None and time.monotonic() < c[0]:
        return c[1]
    return None


async def set_ingest_cutoff(session, cutoff_ts: datetime, reason: str = "manual") -> datetime:
    """Upsert the global checkpoint. Rejects a cutoff far in the future (which
    would silently block all ingestion). Commits and invalidates the cache."""
    cutoff_ts = _as_aware_utc(cutoff_ts)
    if cutoff_ts > _utc_now() + timedelta(seconds=_FUTURE_TOLERANCE_SECONDS):
        raise ValueError(
            f"cutoff_ts {cutoff_ts.isoformat()} is in the future; refusing "
            "(a future cutoff blocks all ingestion)"
        )
    await session.execute(
        sa.text(
            "INSERT INTO ingestion_checkpoint (scope, cutoff_ts, updated_at, reason) "
            "VALUES (:s, :ts, now(), :r) "
            "ON CONFLICT (scope) DO UPDATE SET "
            "  cutoff_ts = EXCLUDED.cutoff_ts, updated_at = now(), reason = EXCLUDED.reason"
        ),
        {"s": CHECKPOINT_SCOPE, "ts": cutoff_ts, "r": reason},
    )
    await session.commit()
    # Refresh (not just drop) the in-process cache so a fresh cutoff is visible
    # immediately and synchronously to same-process readers -- no 30s TTL lag that
    # could serve pre-clear data right after a DB clear. Prime with the effective
    # floor (max of the just-written table cutoff and any env backstop).
    env = _env_cutoff()
    effective = max(c for c in (cutoff_ts, env) if c is not None)
    _prime_cache(effective)
    log.info("ingest_checkpoint: cutoff set to %s (reason=%s)", cutoff_ts.isoformat(), reason)
    return cutoff_ts


async def checkpoint_status(session) -> dict:
    """Observability payload for the admin GET endpoint."""
    table = await _read_table_cutoff(session)
    env = _env_cutoff()
    eff = await get_ingest_cutoff(session, use_cache=False)
    return {
        "scope": CHECKPOINT_SCOPE,
        "cutoff_ts": eff.isoformat() if eff else None,
        "table_cutoff_ts": table.isoformat() if table else None,
        "env_cutoff_ts": env.isoformat() if env else None,
        "in_future": bool(eff and eff > _utc_now()),
    }
