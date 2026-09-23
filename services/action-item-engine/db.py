"""Postgres data access layer for the Action-Item Engine.
 
Uses asyncpg raw SQL (no ORM).
asyncpg does NOT auto-serialize Python dicts to jsonb — always json.dumps().
 
# Schema now managed by Control Plane Alembic migrations (Phase 4 D-05)
"""
from __future__ import annotations
 
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional
 
import asyncpg
 
from models.domain import ActionItemCandidate
 
logger = logging.getLogger(__name__)


async def dedup_check(
    pool: asyncpg.Pool,
    project_id: uuid.UUID,
    kind: str,
    scope_hash: str,
) -> bool:
    """Return True if a blocking item with same (project_id, kind, scope_hash) exists.
 
    Blocks on: open, applied, pending_eval, and recently-dismissed (within 24h).
    The 24h dismissed window prevents rapid re-trigger after a failed eval gate.
    After 24h the dismissed item is no longer a block and the scheduler may retry.
    """
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM action_items "
            "WHERE project_id=$1 AND kind=$2 AND scope_hash=$3 "
            "AND (status IN ('open','applied','pending_eval') "
            "     OR (status='dismissed' AND resolved_at > now() - interval '24 hours'))",
            project_id,
            kind,
            scope_hash,
        )
    return row is not None
 
 
async def maybe_reopen_for_change(
    pool: asyncpg.Pool,
    project_id: uuid.UUID,
    kind: str,
    feature: str,
    new_hash: str,
) -> bool:
    """Check if the stored hash for this (project, kind, feature) differs from new_hash.
 
    If it differs, dismiss the existing open/applied/pending_eval item so a fresh
    candidate can be inserted. Returns True when the existing item was dismissed
    (caller should proceed to insert new candidate); False when hashes match or
    nothing is stored yet (no re-trigger needed).
 
    Hash resolution order:
    1. Applied config — feature_compression_settings.prompt_hash (prompt_compress)
       or feature_model_overrides.usage_hash (model_downgrade). Written on apply.
    2. Fallback: the blocking open/pending_eval item's own payload hash — so an
       un-applied item still refreshes when the underlying prompt/usage changes.
    """
    hash_key = "prompt_hash" if kind == "prompt_compress" else "usage_hash"
    try:
        async with pool.acquire() as conn:
            if kind == "prompt_compress":
                stored_hash = await conn.fetchval(
                    "SELECT prompt_hash FROM feature_compression_settings "
                    "WHERE project_id=$1 AND feature=$2",
                    project_id, feature,
                )
            elif kind == "model_downgrade":
                stored_hash = await conn.fetchval(
                    "SELECT usage_hash FROM feature_model_overrides "
                    "WHERE project_id=$1 AND feature=$2",
                    project_id, feature,
                )
            else:
                return False
 
            if stored_hash is None:
                # No applied config — compare against the blocking item's own
                # detected hash so stale un-applied items refresh on change.
                stored_hash = await conn.fetchval(
                    "SELECT payload->>$4 FROM action_items "
                    "WHERE project_id=$1 AND kind=$2 AND scope->>'feature' = $3 "
                    "AND status IN ('open','pending_eval') "
                    "ORDER BY created_at DESC LIMIT 1",
                    project_id, kind, feature, hash_key,
                )
 
            if not stored_hash or stored_hash == new_hash:
                return False
 
            # Hash differs — dismiss the existing blocking item so a new one can be inserted.
            # Match by project_id + kind + feature (via scope JSONB) rather than scope_hash
            # so we don't need to recompute the hash in SQL (MD5 of canonical JSON).
            result = await conn.execute(
                "UPDATE action_items SET status='dismissed', resolved_at=now() "
                "WHERE project_id=$1 AND kind=$2 "
                "AND scope->>'feature' = $3 "
                "AND status IN ('open','applied','pending_eval')",
                project_id, kind, feature,
            )
            dismissed = result != "UPDATE 0"
            if dismissed:
                logger.info(
                    "maybe_reopen_for_change: dismissed stale item kind=%s project=%s feature=%s (hash changed)",
                    kind, project_id, feature,
                )
            return True  # hash changed — caller must insert new candidate regardless
    except Exception as exc:
        logger.warning("maybe_reopen_for_change: error for kind=%s project=%s feature=%s: %s", kind, project_id, feature, exc)
        return False
 
 
async def insert_action_item(pool: asyncpg.Pool, item: ActionItemCandidate) -> None:
    """Insert a new action item.
 
    Status is taken from item.initial_status (defaults to 'open'; eval_required kinds
    use 'pending_eval' so the item is invisible until background eval promotes it).
 
    IMPORTANT: scope and payload are json.dumps()'d strings — asyncpg does not
    accept Python dicts for jsonb columns (RESEARCH.md Pitfall 1).
    """
    status = getattr(item, "initial_status", "open")
    async with pool.acquire() as conn:
        await conn.execute(
            # ON CONFLICT mirrors dedup_check at the DB level: if a concurrent
            # cycle already created a blocking item for the same scope, skip
            # silently. Partial index (migration 0009) covers open/applied; the
            # DO NOTHING here covers pending_eval and recent dismissed rows that
            # passed the dedup_check but lost the race with a concurrent insert.
            "INSERT INTO action_items "
            "(id, project_id, kind, scope, scope_hash, est_savings_usd_yr, "
            " quality_risk, status, payload) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) "
            "ON CONFLICT (project_id, kind, scope_hash) "
            "WHERE status IN ('open', 'applied') DO NOTHING",
            item.id,
            item.project_id,
            item.kind,
            json.dumps(item.scope),
            item.scope_hash,
            item.est_savings_usd_yr,
            item.quality_risk,
            status,
            json.dumps(item.payload),
        )


async def backfill_action_item_evidence(pool: asyncpg.Pool, item: ActionItemCandidate) -> bool:
    """Attach or upgrade detection evidence on an existing open/applied item.

    This deliberately merges only ``detection_evidence``: historical savings,
    recommendation and lifecycle state remain the original recommendation's record.
    Orchestration samples produced before LLM handoff generation are upgraded
    when every stored suggestion is the deterministic sequence-diff fallback;
    samples stored before Langfuse I/O capture are also upgraded when their
    parent/child inputs are empty. Swarm samples stored before I/O capture are
    similarly upgraded when every sibling output is empty.
    Context-chain samples produced before the Langfuse ``io`` field was
    requested (pre-fix) persisted every hop's ``input`` as an empty string —
    those are upgraded here too so historical items pick up real text once a
    fresh candidate with populated hop input is produced.
    """
    evidence = item.payload.get("detection_evidence")
    if not evidence:
        return False
    samples = evidence.get("samples", []) if isinstance(evidence, dict) else []
    has_llm_suggestions = (
        item.kind == "multi_agent_orchestration_optimization"
        and bool(samples)
        and all(sample.get("suggested_context_source") == "llm" for sample in samples if isinstance(sample, dict))
    )
    has_populated_orchestration_inputs = (
        item.kind == "multi_agent_orchestration_optimization"
        and any(
            (sample.get("parent") or {}).get("input", "").strip()
            and (sample.get("child") or {}).get("input", "").strip()
            for sample in samples if isinstance(sample, dict)
        )
    )
    has_populated_context_hops = (
        item.kind == "multi_agent_context_optimization"
        and bool(samples)
        and any(
            (hop.get("input") or "").strip()
            for sample in samples if isinstance(sample, dict)
            for hop in (sample.get("hops") or [])
            if isinstance(hop, dict)
        )
    )
    has_populated_swarm_outputs = (
        item.kind == "swarm_duplicate_work_detection"
        and any(
            (sibling.get("output") or "").strip()
            for sample in samples if isinstance(sample, dict)
            for sibling in (sample.get("siblings") or [])
            if isinstance(sibling, dict)
        )
    )
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE action_items SET payload = COALESCE(payload, '{}'::jsonb) || "
            "jsonb_build_object('detection_evidence', $4::jsonb) "
            "WHERE project_id=$1 AND kind=$2 AND scope_hash=$3 "
            "AND status IN ('open', 'applied') AND ("
            "NOT (payload ? 'detection_evidence') OR ("
            "$2 = 'multi_agent_orchestration_optimization' AND "
            "$5::boolean AND "
            "NOT jsonb_path_exists(COALESCE(payload->'detection_evidence', '{}'::jsonb), "
            "'$.samples[*] ? (@.suggested_context_source == \"llm\")')"
            ") OR ("
            "$2 = 'multi_agent_orchestration_optimization' AND "
            "$7::boolean AND "
            "NOT jsonb_path_exists(COALESCE(payload->'detection_evidence', '{}'::jsonb), "
            "'$.samples[*] ? (@.parent.input != \"\" && @.child.input != \"\")')"
            ") OR ("
            "$2 = 'multi_agent_context_optimization' AND "
            "$6::boolean AND "
            "NOT jsonb_path_exists(COALESCE(payload->'detection_evidence', '{}'::jsonb), "
            "'$.samples[*].hops[*] ? (@.input != \"\")')"
            ") OR ("
            "$2 = 'swarm_duplicate_work_detection' AND "
            "$8::boolean AND "
            "NOT jsonb_path_exists(COALESCE(payload->'detection_evidence', '{}'::jsonb), "
            "'$.samples[*].siblings[*] ? (@.output != \"\")')"
            "))",
            item.project_id, item.kind, item.scope_hash, json.dumps(evidence),
            has_llm_suggestions, has_populated_context_hops,
            has_populated_orchestration_inputs, has_populated_swarm_outputs,
        )
    return result != "UPDATE 0"
 
 
async def get_action_items(
    pool: asyncpg.Pool,
    project_id: Optional[uuid.UUID] = None,
    statuses: Optional[list[str]] = None,
) -> list[dict[str, Any]]:
    """Fetch action items ordered by created_at DESC.
 
    When project_id is None, returns all items (admin cross-project view).
    When statuses is provided, filters to matching status values (e.g. ['open']).
    """
    cols = (
        "SELECT id, project_id, kind, scope, scope_hash, "
        "est_savings_usd_yr, quality_risk, status, payload, "
        "created_at, resolved_at FROM action_items"
    )
    conditions: list[str] = []
    args: list[Any] = []
 
    if project_id is not None:
        args.append(project_id)
        conditions.append(f"project_id=${len(args)}")
 
    effective_statuses = statuses if statuses is not None else ["open", "applied"]
    args.append(effective_statuses)
    conditions.append(f"status = ANY(${len(args)})")
 
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    query = f"{cols}{where} ORDER BY created_at DESC"
 
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *args)
    return [dict(r) for r in rows]
 
 
async def get_action_item_by_id(
    pool: asyncpg.Pool,
    item_id: uuid.UUID,
    project_id: Optional[uuid.UUID] = None,
) -> Optional[dict[str, Any]]:
    """Fetch a single action item by id.
 
    If project_id is provided, scopes the query for multi-tenancy isolation.
    If None, fetches by item_id only (used when project context is unavailable).
    """
    async with pool.acquire() as conn:
        if project_id is not None:
            row = await conn.fetchrow(
                "SELECT id, project_id, kind, scope, scope_hash, "
                "est_savings_usd_yr, quality_risk, status, payload, "
                "created_at, resolved_at "
                "FROM action_items WHERE id=$1 AND project_id=$2",
                item_id,
                project_id,
            )
        else:
            row = await conn.fetchrow(
                "SELECT id, project_id, kind, scope, scope_hash, "
                "est_savings_usd_yr, quality_risk, status, payload, "
                "created_at, resolved_at "
                "FROM action_items WHERE id=$1",
                item_id,
            )
    return dict(row) if row else None
 
 
async def update_action_item_status(
    pool: asyncpg.Pool,
    item_id: uuid.UUID,
    status: str,
    resolved_at: Optional[datetime] = None,
) -> bool:
    """Update action item status. Returns False if row not found."""
    if resolved_at is None and status in ("applied", "dismissed"):
        resolved_at = datetime.now(timezone.utc)
    elif status == "open":
        resolved_at = None  # clear resolved_at when resetting to open
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE action_items SET status=$1, resolved_at=$2 WHERE id=$3",
            status,
            resolved_at,
            item_id,
        )
    # asyncpg returns 'UPDATE N' string; N=0 means row not found
    return result != "UPDATE 0"
 
 
async def record_action_item_history(
    pool: asyncpg.Pool,
    item_id: uuid.UUID,
    project_id: Optional[uuid.UUID],
    kind: str,
    feature: str,
    from_status: str,
    to_status: str,
    payload: Any,
    scope: Any,
) -> None:
    """Insert a row into action_item_history for every status transition.
 
    asyncpg requires json.dumps() for jsonb params.
    Errors are logged but never raised — history is best-effort.
    """
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO action_item_history
                   (action_item_id, project_id, kind, feature,
                    from_status, to_status, payload, scope)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8)""",
                item_id,
                project_id,
                kind,
                feature or "",
                from_status,
                to_status,
                json.dumps(payload) if isinstance(payload, (dict, list)) else (payload or "{}"),
                json.dumps(scope) if isinstance(scope, (dict, list)) else (scope or "{}"),
            )
    except Exception as exc:
        logger.warning("record_action_item_history: failed for item_id=%s: %s", item_id, exc)
 
 
async def get_action_item_history(
    pool: asyncpg.Pool,
    project_id: Optional[uuid.UUID] = None,
    feature: Optional[str] = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Fetch action_item_history rows ordered by changed_at DESC."""
    conditions: list[str] = []
    args: list[Any] = []
 
    if project_id is not None:
        args.append(project_id)
        conditions.append(f"project_id=${len(args)}")
 
    if feature:
        args.append(feature)
        conditions.append(f"feature=${len(args)}")
 
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    args.append(limit)
    query = (
        "SELECT id, action_item_id, project_id, kind, feature, "
        "from_status, to_status, changed_at, payload, scope "
        f"FROM action_item_history{where} "
        f"ORDER BY changed_at DESC LIMIT ${len(args)}"
    )
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *args)
    return [dict(r) for r in rows]
 
 
async def get_all_project_keys(pool: asyncpg.Pool) -> list[str]:
    """Return all project slugs (projects.key) ordered alphabetically.
 
    Used by the /projects endpoint so the dashboard dropdown reflects whatever
    projects exist in Postgres — including those auto-seeded from Langfuse discovery.
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT key FROM projects ORDER BY key")
    return [r["key"] for r in rows]
 
 
async def upsert_projects_by_keys(
    pool: asyncpg.Pool,
    keys: list[str],
) -> None:
    """Auto-create projects rows for any slug not yet in the projects table.
 
    Uses INSERT ... ON CONFLICT (key) DO NOTHING so existing rows are untouched.
    tenant_id is left NULL (single-tenant / demo mode); name defaults to the slug.
    This ensures Langfuse-discovered ae.project:<slug> tags always resolve to a
    valid projects.id so the action_items FK is never violated.
    """
    if not keys:
        return
    async with pool.acquire() as conn:
        await conn.executemany(
            "INSERT INTO projects (key, name) VALUES ($1, $2) ON CONFLICT (key) DO NOTHING",
            [(k, k) for k in keys],
        )
 
 
async def get_project_uuids_by_keys(
    pool: asyncpg.Pool,
    keys: list[str],
) -> dict[str, uuid.UUID]:
    """Batch-resolve project slugs (projects.key) to their UUIDs (projects.id).
 
    Used by scheduler.discover_active_scopes to map Langfuse ae.project:<slug>
    tags to valid project UUIDs before inserting action_items rows, keeping the
    action_items.project_id FK constraint intact.
 
    Returns {slug: uuid} for slugs that exist in the projects table.
    Slugs with no matching row are omitted — caller should log and skip those.
    """
    if not keys:
        return {}
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, key FROM projects WHERE key = ANY($1::text[])",
            keys,
        )
    return {r["key"]: r["id"] for r in rows}


async def has_conflicting_live_item(
    pool: asyncpg.Pool,
    item_id: uuid.UUID,
    project_id: Optional[uuid.UUID],
    kind: str,
    scope_hash: Optional[str],
) -> bool:
    """Return True if a DIFFERENT item already occupies this (project, kind, scope).

    Used by the reopen path. Deliberately NOT dedup_check: that helper blocks on
    'dismissed within 24h', which would match the very row being reopened and make
    reopen permanently impossible for a just-dismissed item. Here we exclude the
    subject row (id <> $1) and block only on live statuses, because resurrecting a
    dismissed item is the caller's explicit intent.

    scope_hash is nullable on action_items; without one there is nothing to
    de-duplicate against, so the caller is allowed to proceed.
    """
    if not scope_hash:
        return False
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id FROM action_items "
            "WHERE id <> $1 AND project_id IS NOT DISTINCT FROM $2 "
            "AND kind = $3 AND scope_hash = $4 "
            "AND status IN ('open', 'applied', 'pending_eval')",
            item_id,
            project_id,
            kind,
            scope_hash,
        )
    return row is not None
