"""Scheduler integration for the Action-Item Engine.

run_all_rules: async coroutine that evaluates all 14 committed rules for all active projects.
register_jobs: adds run_all_rules to the APScheduler AsyncIOScheduler.

Project discovery: reads ACTIVE_PROJECT_IDS env var (comma-separated UUIDs).
Phase 4 Control Plane will populate this from the projects table.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI

from _checkpoint import get_ingest_cutoff as _get_ingest_cutoff
from _dsn import normalize_asyncpg_pool_url
from db import backfill_action_item_evidence, dedup_check, insert_action_item, maybe_reopen_for_change
from models.domain import compute_scope_hash
from rules.batch_candidate import evaluate_batch_candidate
from rules.cache_drift import evaluate_cache_drift
from rules.enable_cache import evaluate_enable_cache
from rules.governance_gap import evaluate_governance_gap
from rules.model_downgrade import evaluate_model_downgrade
from rules.multi_agent_context_optimization import evaluate_multi_agent_context_optimization
from rules.multi_agent_orchestration_optimization import evaluate_multi_agent_orchestration_optimization
from rules.multi_agent_optimization import evaluate_multi_agent_optimization
from rules.prompt_compress import evaluate_prompt_compress
from rules.reasoning_effort_tuning import evaluate_reasoning_effort_tuning
from rules.runaway_risk import evaluate_runaway_risk
from rules.swarm_duplicate_work_detection import evaluate_swarm_duplicate_work_detection
from rules.untagged_spend import evaluate_untagged_spend
from rules.verbose_output_detection import evaluate_verbose_output_detection

logger = logging.getLogger(__name__)

# Strong references to background eval tasks so they are not GC'd before completion.
# Tasks are automatically removed from the set when done.
_BACKGROUND_EVAL_TASKS: set = set()

# Max lookback for rule evaluation and annualization. Rules always analyze the
# actual observed history since the ingestion checkpoint (see
# _effective_window_hours) up to this ceiling — a brand-new project with 3
# hours of data annualizes off those 3 hours, not off a full window's worth of
# assumed traffic; a mature project caps at this many hours of trailing
# history so old behavior doesn't dominate forever. RULE_EVAL_WINDOW_HOURS env
# var overrides. Default 90 days.
_DEFAULT_WINDOW_HOURS = 24 * 90
_DEFAULT_INTERVAL_SECONDS = 3600
_DEFAULT_PER_RULE_TIMEOUT_SECONDS = 60
_DEFAULT_ADAPTIVE_INTERVAL_MULTIPLIER = 1.2
_DEFAULT_MAX_INTERVAL_SECONDS = 21_600

# Name hashed into the Postgres session-level advisory lock that enforces a
# single active scheduler across processes/workers (Dockerfile CMD uses
# --workers 1, but this guards against accidental multi-instance deploys).
_SCHEDULER_LOCK_NAME = "aep_aie_scheduler"


def scheduler_advisory_lock_key() -> int:
    """Stable signed 64-bit key for pg_try_advisory_lock derived from a name.

    blake2b(name, 8 bytes) → signed int fits Postgres' bigint advisory-lock
    argument. Constant for a given name (value: 1738393669635122074).
    """
    digest = hashlib.blake2b(_SCHEDULER_LOCK_NAME.encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


def _env_flag(name: str, default: bool) -> bool:
    """Read a boolean env var (true/1/yes = True)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "")


async def _connect_lock_connection() -> Any:
    """Open the DEDICATED direct connection that holds the scheduler advisory lock.

    ALWAYS uses the direct ``DATABASE_URL``, NEVER ``DATABASE_POOLER_URL``:
    session-level advisory locks are held for the life of a backend session, which
    is incompatible with PgBouncer transaction pooling (each transaction may land
    on a different backend, so the lock would appear to vanish). Applies the SAME
    DSN/SSL normalization the pool uses. Sets ``application_name=aep-aie-lock`` and
    NO ``statement_timeout`` — this connection only holds a lock, it runs no queries.
    """
    db_url, db_ssl = normalize_asyncpg_pool_url(os.environ["DATABASE_URL"])
    return await asyncpg.connect(
        db_url,
        ssl=db_ssl,
        server_settings={"application_name": "aep-aie-lock"},
    )


async def acquire_scheduler_lock(pool: Any) -> "tuple[Any, bool]":
    """Try to grab the process-lifetime scheduler advisory lock on a dedicated conn.

    The lock lives on its OWN direct ``asyncpg.connect`` connection (see
    ``_connect_lock_connection``) — it does NOT consume a pool slot, so the pool's
    whole ``max_size`` budget stays available for jobs + API requests.

    Returns ``(lock_conn, should_register)``:
      * ``(conn, True)``  — lock acquired; hold ``conn`` for process lifetime and
        close it via ``release_scheduler_lock`` on shutdown.
      * ``(None, False)`` — another instance holds the lock; caller must NOT
        register jobs.
      * ``(None, True)``  — lock could not be evaluated (no pool, the dedicated
        connect failed, or the query errored); caller registers jobs under the
        single-instance assumption (degrade-open, matches prior behavior).

    ``pool`` is used only as a DB-liveness signal: when it is ``None`` the DB was
    unreachable at boot, so we degrade-open rather than attempt a doomed connect.
    """
    if pool is None:
        logger.warning(
            "scheduler: no DB pool at boot — registering jobs under single-instance "
            "assumption (no advisory lock)"
        )
        return None, True
    try:
        conn = await _connect_lock_connection()
    except Exception as exc:  # noqa: BLE001 -- degrade-open: pool exists but lock connect failed
        logger.warning(
            "scheduler: dedicated lock connection failed (%s) — single-instance assumption", exc
        )
        return None, True
    try:
        got = await conn.fetchval("SELECT pg_try_advisory_lock($1)", scheduler_advisory_lock_key())
    except Exception as exc:  # noqa: BLE001
        logger.warning("scheduler: advisory lock query failed (%s) — single-instance assumption", exc)
        await _close_lock_connection(conn)
        return None, True
    if got:
        logger.info("scheduler: advisory lock acquired (key=%d)", scheduler_advisory_lock_key())
        return conn, True
    logger.warning("scheduler disabled: another AIE instance holds the advisory lock")
    await _close_lock_connection(conn)
    return None, False


async def _close_lock_connection(lock_conn: Any) -> None:
    """Best-effort close of the dedicated lock connection."""
    if lock_conn is None:
        return
    try:
        await lock_conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("scheduler: closing lock connection failed (ignored): %s", exc)


async def release_scheduler_lock(lock_conn: Any) -> None:
    """Release the advisory lock and CLOSE its dedicated direct connection.

    The lock is auto-released when the connection closes, but we unlock explicitly
    first for clarity/promptness. Never raises — teardown is best-effort.
    """
    if lock_conn is None:
        return
    try:
        await lock_conn.execute("SELECT pg_advisory_unlock($1)", scheduler_advisory_lock_key())
    except Exception as exc:  # noqa: BLE001
        logger.debug("scheduler: pg_advisory_unlock failed (ignored): %s", exc)
    await _close_lock_connection(lock_conn)


def _get_active_projects() -> list[uuid.UUID]:
    """Read ACTIVE_PROJECT_IDS env var and return list of UUID objects."""
    raw = os.environ.get("ACTIVE_PROJECT_IDS", "")
    if not raw.strip():
        return []
    result = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                result.append(uuid.UUID(part))
            except ValueError:
                logger.warning("scheduler: invalid project UUID in ACTIVE_PROJECT_IDS: %s", part)
    return result


async def _discover_projects_from_db(pool: Any) -> list[uuid.UUID]:
    """Query the projects table for all registered project IDs."""
    if pool is None:
        return []
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT id FROM projects")
        return [row["id"] for row in rows]
    except Exception as exc:
        logger.warning("scheduler: projects table query failed: %s", exc)
        return []


def _get_active_features() -> list[str]:
    """Read ACTIVE_FEATURES env var (comma-separated). Returns [] if not set (use DB discovery)."""
    raw = os.environ.get("ACTIVE_FEATURES", "")
    return [f.strip() for f in raw.split(",") if f.strip()]


async def _discover_features_from_langfuse(
    langfuse: Any, project_tag: str, window_hours: int
) -> list[str]:
    """Scan recent Langfuse traces for ae.feature:* tags for this project.

    Returns sorted list of unique feature names found in the eval window.
    Falls back to [] on any error — caller handles empty gracefully.
    """
    from datetime import timedelta, timezone as tz
    import datetime as dt
    try:
        now = dt.datetime.now(tz.utc)
        from_ts = now - timedelta(hours=window_hours)
        prefix = "ae.feature:"
        features: set[str] = set()
        for page in range(1, 21):  # cap at 2000 traces
            result = await langfuse.trace.list(
                tags=[f"ae.project:{project_tag}"],
                from_timestamp=from_ts,
                to_timestamp=now,
                limit=100,
                page=page,
                fields="core",
            )
            batch = getattr(result, "data", None) or []
            for trace in batch:
                for tag in getattr(trace, "tags", []) or []:
                    if tag.startswith(prefix):
                        features.add(tag[len(prefix):])
            if len(batch) < 100:
                break
        return sorted(features)
    except Exception as exc:
        logger.warning("scheduler: Langfuse feature scan failed for project=%s: %s", project_tag, exc)
        return []


async def ensure_project_features_table(pool: Any) -> None:
    """Create project_features cache table if it doesn't exist (idempotent)."""
    if pool is None:
        return
    try:
        async with pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS project_features (
                    project_key TEXT NOT NULL,
                    feature     TEXT NOT NULL,
                    synced_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (project_key, feature)
                )
            """)
        logger.info("scheduler: project_features table ready")
    except Exception as exc:
        logger.warning("scheduler: could not create project_features table: %s", exc)


async def sync_features_to_db(pool: Any, langfuse: Any, window_hours: int) -> None:
    """Discover features from Langfuse for all projects and cache in project_features.

    Called at startup (immediately) and periodically so the scheduler reads
    from DB — no Langfuse call per rule-evaluation cycle.
    """
    if pool is None:
        return
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT id, key FROM projects")
        project_key_map = {row["id"]: row["key"] for row in rows}
    except Exception as exc:
        logger.warning("scheduler: sync_features_to_db could not load projects: %s", exc)
        return

    for project_id, project_key in project_key_map.items():
        features = await _discover_features_from_langfuse(langfuse, project_key, window_hours)
        if not features:
            logger.debug("scheduler: no features discovered from Langfuse for project=%s", project_key)
            continue
        try:
            async with pool.acquire() as conn:
                await conn.executemany(
                    """
                    INSERT INTO project_features (project_key, feature, synced_at)
                    VALUES ($1, $2, now())
                    ON CONFLICT (project_key, feature) DO UPDATE SET synced_at = now()
                    """,
                    [(project_key, f) for f in features],
                )
            logger.info(
                "scheduler: synced %d features to DB for project=%s: %s",
                len(features), project_key, features,
            )
        except Exception as exc:
            logger.warning("scheduler: DB write failed for project=%s features: %s", project_key, exc)


async def _get_features_for_project(
    pool: Any, langfuse: Any, project_id: uuid.UUID, project_key: str, window_hours: int
) -> list[str]:
    """Read features from project_features cache. Falls back to direct Langfuse scan if empty."""
    # 1. Try DB cache first
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT feature FROM project_features WHERE project_key = $1 ORDER BY feature",
                    project_key,
                )
            if rows:
                features = [row["feature"] for row in rows]
                logger.info(
                    "scheduler: loaded %d features from DB cache for project=%s: %s",
                    len(features), project_key, features,
                )
                return features
        except Exception as exc:
            logger.warning("scheduler: project_features read failed for project=%s: %s", project_key, exc)

    # 2. Fallback: scan Langfuse directly (first run before sync completes)
    logger.info("scheduler: DB cache empty for project=%s — falling back to Langfuse scan", project_key)
    return await _discover_features_from_langfuse(langfuse, project_key, window_hours)


async def _persist_candidates(pool: Any, candidates: list, langfuse: Any = None) -> None:
    """Dedup-check and insert each ActionItemCandidate.

    For prompt_compress and model_downgrade: when a dedup hit exists, compare the
    stored hash against the candidate's prompt_hash / usage_hash. If the hash differs,
    dismiss the stale item and fall through to insert a fresh pending_eval candidate.

    After inserting a pending_eval item, fire a background eval task immediately so
    the item transitions to open/dismissed without requiring manual trigger-eval.
    """
    for candidate in candidates:
        try:
            feature = candidate.scope.get("feature", "") if isinstance(candidate.scope, dict) else ""
            kind = candidate.kind

            # Hash-based re-trigger check for prompt_compress and model_downgrade.
            # This runs BEFORE the normal dedup_check so we can dismiss stale items.
            if kind in ("prompt_compress", "model_downgrade") and pool is not None:
                hash_key = "prompt_hash" if kind == "prompt_compress" else "usage_hash"
                new_hash = candidate.payload.get(hash_key, "")
                if new_hash:
                    hash_changed = await maybe_reopen_for_change(
                        pool, candidate.project_id, kind, feature, new_hash
                    )
                    if hash_changed:
                        # Old item was dismissed; fall through to insert fresh candidate.
                        logger.info(
                            "scheduler: hash changed — inserting fresh candidate kind=%s project=%s feature=%s",
                            kind, candidate.project_id, feature,
                        )
                        await insert_action_item(pool, candidate)
                        await _maybe_fire_background_eval(pool, langfuse, candidate)
                        continue

            exists = await dedup_check(pool, candidate.project_id, kind, candidate.scope_hash)
            if exists:
                if await backfill_action_item_evidence(pool, candidate):
                    logger.info(
                        "scheduler: backfilled detection evidence kind=%s project=%s scope_hash=%s",
                        kind, candidate.project_id, candidate.scope_hash,
                    )
                logger.debug(
                    "scheduler: dedup skip kind=%s project=%s scope_hash=%s",
                    kind, candidate.project_id, candidate.scope_hash,
                )
                continue
            await insert_action_item(pool, candidate)
            logger.info(
                "scheduler: inserted action item kind=%s project=%s id=%s",
                kind, candidate.project_id, candidate.id,
            )
            await _maybe_fire_background_eval(pool, langfuse, candidate)
        except Exception as exc:
            logger.error("scheduler: persist error for %s: %s", candidate.kind, exc)


async def _maybe_fire_background_eval(pool: Any, langfuse: Any, candidate: Any) -> None:
    """Fire background eval task for pending_eval items (non-blocking)."""
    if getattr(candidate, "initial_status", "open") != "pending_eval":
        return
    if pool is None or langfuse is None:
        return
    try:
        from domains.eval_gate.runner import run_eval_and_promote
        task = asyncio.create_task(
            run_eval_and_promote(
                item_id=candidate.id,
                pool=pool,
                langfuse=langfuse,
            ),
            name=f"eval-{candidate.kind}-{candidate.id}",
        )
        _BACKGROUND_EVAL_TASKS.add(task)
        task.add_done_callback(_BACKGROUND_EVAL_TASKS.discard)
        logger.info(
            "scheduler: background eval task fired for item_id=%s kind=%s",
            candidate.id, candidate.kind,
        )
    except Exception as exc:
        logger.warning("scheduler: could not fire background eval for %s: %s", candidate.id, exc)


# ``_get_ingest_cutoff`` is imported at module top from ``_checkpoint`` (re-exported
# for backward compatibility with tests and ``rules.governance_gap`` /
# ``verify_runner``, which import the same helper without a circular import).


async def _effective_window_hours(pool: Any, window_hours: int) -> float:
    """Analyze the actual observed history since the ingestion checkpoint,
    capped at ``window_hours`` (the max-lookback ceiling — see
    ``_DEFAULT_WINDOW_HOURS``), rather than assuming a fixed window's worth of
    traffic always exists.

    A brand-new project (or one just after a DB clear) has a cutoff near
    ``now()``, so the effective window collapses toward however many hours
    have actually elapsed — 3 hours of real history annualizes off 3 hours,
    not off a full window of assumed traffic. As genuine post-cutoff traffic
    accumulates, the effective window grows until it hits the ``window_hours``
    ceiling, after which mature projects use a fixed trailing lookback so
    very old behavior doesn't dominate the estimate forever.

    Each rule uses this single value for BOTH its query window
    (``from_ts = now - window_hours``) AND its per-day annualization denominator
    (``calls_per_day = n / max(window_hours, 1) * 24``), so the savings math stays
    self-consistent: fewer observed calls over a proportionally shorter window is the
    same rate, and the rules' ``max(window_hours, 1)`` floor prevents any
    small-window annualization blow-up. Kill switch: ``AIE_INGEST_CHECKPOINT_ENABLED=false``.
    """
    if os.environ.get("AIE_INGEST_CHECKPOINT_ENABLED", "true").strip().lower() in ("0", "false", "no"):
        return float(window_hours)
    cutoff = await _get_ingest_cutoff(pool)
    if cutoff is None:
        return float(window_hours)
    hours_since = (datetime.now(timezone.utc) - cutoff).total_seconds() / 3600.0
    effective = max(0.0, min(float(window_hours), hours_since))
    if effective < float(window_hours):
        logger.info(
            "scheduler: rule window floored to ingestion checkpoint %s -> %.4fh (was %dh)",
            cutoff.isoformat(), effective, window_hours,
        )
    return effective


async def run_all_rules(app_state: Any) -> None:
    """Evaluate all 8 rules for all active projects and persist results.

    This coroutine is called by APScheduler AsyncIOScheduler on interval.
    It must NEVER raise — all errors are logged and swallowed.
    """
    pool = app_state.pool
    langfuse = app_state.langfuse
    economics_client = app_state.economics_client

    active_projects = _get_active_projects()
    if not active_projects:
        # Fall back to DB discovery when ACTIVE_PROJECT_IDS not set
        active_projects = await _discover_projects_from_db(pool)
        logger.debug("scheduler: discovered active projects from DB: %s", active_projects)
    if not active_projects:
        logger.warning("scheduler: no active projects found (env or DB) — skipping rule evaluation")
        return

    # Build a project_id → key map for Langfuse tag scoping
    project_key_map: dict[uuid.UUID, str] = {}
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                rows = await conn.fetch("SELECT id, key FROM projects")
            project_key_map = {row["id"]: row["key"] for row in rows}
        except Exception as exc:
            logger.warning("scheduler: could not build project key map: %s", exc)

    window_hours = int(os.environ.get("RULE_EVAL_WINDOW_HOURS", str(_DEFAULT_WINDOW_HOURS)))
    # Floor the analysis window to the durable ingestion checkpoint so a manual DB
    # clear is not silently undone by regenerating opportunities from pre-cutoff
    # Langfuse traces. Steady-state no-op (cutoff far in the past); collapses toward
    # 0 right after a clear. See _effective_window_hours.
    effective_window_hours = await _effective_window_hours(pool, window_hours)
    # Raw durable cutoff (shared with economics) threaded into the direct
    # llm_call_facts readers so their aggregate/verify windows also floor to it.
    ingest_cutoff = await _get_ingest_cutoff(pool)
    per_rule_timeout = int(os.environ.get("PER_RULE_TIMEOUT_SECONDS", str(_DEFAULT_PER_RULE_TIMEOUT_SECONDS)))
    env_features = _get_active_features()  # optional override; empty = discover from DB per project

    for project_id in active_projects:
        # Use the project key for Langfuse tag lookups; fall back to UUID string
        project_tag = project_key_map.get(project_id, str(project_id))
        logger.info("scheduler: evaluating rules for project=%s (tag=%s)", project_id, project_tag)

        # Discover features: env var overrides, otherwise DB cache → Langfuse fallback
        active_features = env_features if env_features else await _get_features_for_project(
            pool, langfuse, project_id, project_tag, effective_window_hours
        )
        logger.info(
            "scheduler: DEBUG active_features for project=%s (env_features=%s): %s",
            project_id, env_features, active_features,
        )
        if not active_features:
            logger.info("scheduler: no features found for project=%s — skipping feature-level rules", project_id)

        # Project-level rules (no feature dimension)
        for rule_fn, rule_name, kwargs in [
            (evaluate_runaway_risk, "runaway_risk", {"economics_client": economics_client, "langfuse": langfuse}),
            (evaluate_governance_gap, "governance_gap", {"langfuse": langfuse, "pool": pool, "cutoff": ingest_cutoff}),  # re-enabled: Postgres-backed, fits per-rule timeout
        ]:
            try:
                candidates = await asyncio.wait_for(
                    rule_fn(project_tag, effective_window_hours, **kwargs),
                    timeout=per_rule_timeout,
                )
                # Rewrite candidate project_id to the real UUID
                for c in candidates:
                    c.project_id = project_id
                await _persist_candidates(pool, candidates, langfuse)
            except asyncio.TimeoutError:
                logger.error("scheduler: rule %s timed out after %ds for project=%s", rule_name, per_rule_timeout, project_id)
            except Exception as exc:
                logger.error("scheduler: rule %s error for project=%s: %s", rule_name, project_id, exc)

        # Feature-level rules
        # pre_scope: if set, scope_hash is pre-computable → dedup check fires before the rule
        # runs (skips expensive Langfuse pagination when open item already exists).
        # None means scope has a dynamic dimension discovered inside the rule (e.g. usecase).
        for feature in active_features:
            for rule_fn, rule_name, pre_scope, kwargs in [
                (evaluate_prompt_compress, "prompt_compress", {"feature": feature},
                 {"economics_client": economics_client, "langfuse": langfuse}),
                (evaluate_model_downgrade, "model_downgrade", {"feature": feature},
                 {"economics_client": economics_client, "langfuse": langfuse}),
                (evaluate_enable_cache, "enable_cache", {"feature": feature},
                 {"langfuse": langfuse}),
                (evaluate_batch_candidate, "batch_candidate", None,
                 {"langfuse": langfuse, "litellm_client": getattr(app_state, "litellm_client", None)}),
                (evaluate_cache_drift, "cache_drift", None,
                 {"langfuse": langfuse}),
                (evaluate_reasoning_effort_tuning, "reasoning_effort_tuning", None,
                 {"langfuse": langfuse}),
                (evaluate_verbose_output_detection, "verbose_output_detection", None,
                 {"langfuse": langfuse}),
                (evaluate_multi_agent_optimization, "multi_agent_optimization", None,
                 {"langfuse": langfuse, "litellm_client": getattr(app_state, "litellm_client", None)}),
                (evaluate_swarm_duplicate_work_detection, "swarm_duplicate_work_detection", None,
                 {"langfuse": langfuse}),
            ]:
                try:
                    # Pre-scope dedup check — skip expensive Langfuse fetch when item is current.
                    # For prompt_compress and model_downgrade we must NOT skip here because the
                    # hash comparison in _persist_candidates may dismiss the stale item and insert
                    # a new one. Only skip for other kinds where dedup is final.
                    if pre_scope is not None and pool is not None and rule_name not in ("prompt_compress", "model_downgrade"):
                        scope_hash = compute_scope_hash(pre_scope)
                        if await dedup_check(pool, project_id, rule_name, scope_hash):
                            logger.info(
                                "scheduler: pre-check skip kind=%s project=%s feature=%s",
                                rule_name, project_id, feature,
                            )
                            continue
                    candidates = await asyncio.wait_for(
                        rule_fn(project_tag, feature, effective_window_hours, **kwargs),
                        timeout=per_rule_timeout,
                    )
                    for c in candidates:
                        c.project_id = project_id
                    await _persist_candidates(pool, candidates, langfuse)
                except asyncio.TimeoutError:
                    logger.error("scheduler: rule %s timed out after %ds for project=%s feature=%s", rule_name, per_rule_timeout, project_id, feature)
                except Exception as exc:
                    logger.error(
                        "scheduler: rule %s error for project=%s feature=%s: %s",
                        rule_name, project_id, feature, exc,
                    )

    logger.info("scheduler: rule evaluation cycle complete for %d projects", len(active_projects))


async def _run_all_rules_with_state_update(app_state: Any) -> None:
    """Run a bounded-per-rule cycle and schedule its successor on completion."""
    if getattr(app_state, "scheduler_running", False):
        logger.info("scheduler: run already in progress, skipping concurrent trigger")
        return
    app_state.scheduler_running = True
    started_at = datetime.now(timezone.utc)
    app_state.scheduler_last_run_at = started_at
    app_state.scheduler_last_error = None
    succeeded = False
    try:
        # Each rule has its own timeout; a global cap loses useful partial work
        # on large tenant scans.
        await run_all_rules(app_state)
        succeeded = True
        # Count open items as rough proxy for items produced this cycle
        if app_state.pool:
            try:
                async with app_state.pool.acquire() as conn:
                    row = await conn.fetchrow("SELECT COUNT(*) AS n FROM action_items WHERE status='open'")
                    app_state.scheduler_last_item_count = row["n"] if row else None
            except Exception:
                app_state.scheduler_last_item_count = None
    except asyncio.CancelledError:
        logger.info("scheduler: run cancelled (shutdown/reload)")
        raise
    except Exception as exc:
        app_state.scheduler_last_error = str(exc)
        raise
    finally:
        app_state.scheduler_running = False
        duration_seconds = max(0.0, (datetime.now(timezone.utc) - started_at).total_seconds())
        app_state.scheduler_last_duration_seconds = round(duration_seconds, 3)
        failures = 0 if succeeded else int(getattr(app_state, "scheduler_consecutive_failures", 0)) + 1
        app_state.scheduler_consecutive_failures = failures
        minimum = int(os.environ.get("RULE_EVAL_INTERVAL_SECONDS", str(_DEFAULT_INTERVAL_SECONDS)))
        multiplier = float(os.environ.get("RULE_EVAL_ADAPTIVE_INTERVAL_MULTIPLIER", str(_DEFAULT_ADAPTIVE_INTERVAL_MULTIPLIER)))
        maximum = int(os.environ.get("RULE_EVAL_MAX_INTERVAL_SECONDS", str(_DEFAULT_MAX_INTERVAL_SECONDS)))
        delay_seconds = max(minimum, int(duration_seconds * multiplier))
        if failures:
            delay_seconds = max(delay_seconds, minimum * (2 ** min(failures, 6)))
        delay_seconds = min(delay_seconds, maximum)
        next_run = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
        scheduler = getattr(app_state, "scheduler", None)
        if scheduler:
            scheduler.add_job(_run_all_rules_with_state_update, "date", run_date=next_run,
                              args=[app_state], id="run_all_rules", replace_existing=True,
                              misfire_grace_time=int(os.environ.get("RULE_EVAL_MISFIRE_GRACE_SECONDS", "60")))
        app_state.scheduler_next_run_at = next_run
        logger.info("scheduler: cycle finished success=%s duration=%.1fs failures=%d next_run_in=%ds", succeeded, duration_seconds, failures, delay_seconds)


async def sweep_pending_evals(app_state: Any) -> None:
    """Re-fire background eval for orphaned pending_eval items.

    Fire-and-forget eval tasks die on process restart/reload, and eval_runner
    now leaves items pending_eval on infra failures. This periodic sweep picks
    them up and retries (bounded per cycle).
    """
    pool = app_state.pool
    langfuse = app_state.langfuse
    if pool is None or langfuse is None:
        return
    min_age_min = int(os.environ.get("AEP_EVAL_SWEEP_MIN_AGE_MINUTES", "5"))
    batch = int(os.environ.get("AEP_EVAL_SWEEP_BATCH", "10"))
    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, kind FROM action_items WHERE status='pending_eval' "
                "AND created_at < now() - ($1 || ' minutes')::interval "
                "ORDER BY created_at LIMIT $2",
                str(min_age_min), batch,
            )
    except Exception as exc:
        logger.warning("scheduler: pending_eval sweep query failed: %s", exc)
        return
    if not rows:
        return
    logger.info("scheduler: pending_eval sweep retrying %d item(s)", len(rows))
    from domains.eval_gate.runner import run_eval_and_promote
    for row in rows:
        try:
            await run_eval_and_promote(item_id=row["id"], pool=pool, langfuse=langfuse)
        except Exception as exc:
            logger.warning("scheduler: sweep eval failed for %s: %s", row["id"], exc)


def register_jobs(app: FastAPI, scheduler: AsyncIOScheduler) -> None:
    """Add run_all_rules and sync_features jobs to the scheduler (D-04).

    Called in main.py lifespan after scheduler.start().
    interval = RULE_EVAL_INTERVAL_SECONDS env var (default 3600).
    feature_sync_interval = FEATURE_SYNC_INTERVAL_SECONDS env var (default 600).
    """
    interval = int(os.environ.get("RULE_EVAL_INTERVAL_SECONDS", str(_DEFAULT_INTERVAL_SECONDS)))
    scheduler.add_job(
        _run_all_rules_with_state_update,
        "date",
        run_date=datetime.now(timezone.utc),
        args=[app.state],
        id="run_all_rules",
        replace_existing=True,
        misfire_grace_time=int(os.environ.get("RULE_EVAL_MISFIRE_GRACE_SECONDS", "60")),
    )
    # Pre-populate next_run_at from the job
    job = scheduler.get_job("run_all_rules")
    if job and job.next_run_time:
        app.state.scheduler_next_run_at = job.next_run_time
    logger.info("scheduler: run_all_rules registered (minimum interval=%ds; completion-based cadence)", interval)

    # Feature sync job — runs more frequently than rule eval to keep cache fresh
    feature_sync_interval = int(os.environ.get("FEATURE_SYNC_INTERVAL_SECONDS", "600"))
    window_hours = int(os.environ.get("RULE_EVAL_WINDOW_HOURS", str(_DEFAULT_WINDOW_HOURS)))
    scheduler.add_job(
        sync_features_to_db,
        "interval",
        seconds=feature_sync_interval,
        kwargs={"pool": app.state.pool, "langfuse": app.state.langfuse, "window_hours": window_hours},
        id="sync_features",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),  # fire immediately so first rule cycle has data
    )
    logger.info("scheduler: sync_features job registered (interval=%ds)", feature_sync_interval)

    # Pending-eval sweep — retries orphaned/failed background evals.
    sweep_interval = int(os.environ.get("AEP_EVAL_SWEEP_INTERVAL_SECONDS", "300"))
    scheduler.add_job(
        sweep_pending_evals,
        "interval",
        seconds=sweep_interval,
        args=[app.state],
        id="sweep_pending_evals",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    logger.info("scheduler: sweep_pending_evals job registered (interval=%ds)", sweep_interval)

    # Post-apply verification — re-measures cost-per-call after apply and records
    # a history-only verified/verification_regressed event (workstream 5).
    from domains.eval_gate.verify import verify_applied_items  # noqa: PLC0415
    verify_interval = int(os.environ.get("AEP_VERIFY_INTERVAL_SECONDS", "21600"))
    scheduler.add_job(
        verify_applied_items,
        "interval",
        seconds=verify_interval,
        args=[app.state],
        id="verify_applied_items",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    logger.info("scheduler: verify_applied_items job registered (interval=%ds)", verify_interval)

    # Agent discovery (ADR-0014) — infers six-tag identities for no-SDK traffic
    # from Langfuse traces (heuristics → LLM), persists them in
    # discovered_agents, and backfills trace tags. Hourly by default.
    from discovery.job import discovery_enabled, run_agent_discovery  # noqa: PLC0415
    if discovery_enabled():
        discovery_interval = int(os.environ.get("AEP_AGENT_DISCOVERY_INTERVAL_MINUTES", "60")) * 60
        scheduler.add_job(
            run_agent_discovery,
            "interval",
            seconds=discovery_interval,
            args=[app.state],
            id="agent_discovery",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            next_run_time=datetime.now(timezone.utc),  # fire immediately on startup
        )
        logger.info("scheduler: agent_discovery job registered (interval=%ds)", discovery_interval)
    else:
        logger.info("scheduler: agent_discovery disabled (AEP_AGENT_DISCOVERY_ENABLED)")
