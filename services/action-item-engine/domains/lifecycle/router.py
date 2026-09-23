"""Action-item lifecycle: list, detail, apply, dismiss, revert, history.

Endpoints (mounted under /action-items):
  GET  /system-prompt
  GET  ''            (list)
  GET  /history
  GET  /{item_id}
  POST /{item_id}/apply
  POST /{item_id}/dismiss
  POST /{item_id}/reopen
  POST /{item_id}/revert

ORDERING: the literal routes above are declared before `/{item_id}`, or
FastAPI parses 'system-prompt' and 'history' as an item_id.
"""
from __future__ import annotations

import json
import logging
import os
import uuid

from datetime import datetime, timedelta, timezone
from typing import Optional

import asyncpg
import httpx
from db import get_action_item_by_id, get_action_item_history, get_action_items, has_conflicting_live_item, record_action_item_history, update_action_item_status
from deps import get_langfuse, get_pool
from fastapi import APIRouter, Depends, HTTPException
from langfuse.api import AsyncLangfuseAPI
from models.responses import ActionItemDetail, ActionItemListResponse, ApplyResult

from domains._shared import (
    _compute_rationale,
    _extract_system_prompt,
    _parse_jsonb,
    _resolve_project_id,
    _row_to_model,
)
from domains.eval_gate.gate import (
    _fresh_durable_eval_score,
    _get_eval_freshness_hours,
    _get_eval_threshold,
    check_eval_gate,
)

from domains._shared import ACTION_ITEMS_PREFIX

logger = logging.getLogger(__name__)

router = APIRouter(prefix=ACTION_ITEMS_PREFIX, tags=["action-items"])

@router.get("/system-prompt")
async def get_system_prompt(
    project: str,
    feature: str,
    langfuse: AsyncLangfuseAPI = Depends(get_langfuse),
    pool: asyncpg.Pool = Depends(get_pool),
) -> dict:
    """GET /action-items/system-prompt?project=...&feature=...

    Fetches the most recent GENERATION observation for the given project+feature
    from Langfuse and extracts the system prompt from its input field.

    Returns {"system_prompt": str, "observation_id": str, "source": "langfuse"}
    or 404 if no observation found.
    """
    resolved = await _resolve_project_id(pool, project)
    project_tag = str(resolved) if resolved else project

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=168)  # 7 days back

    # Step 1: get scoped trace IDs for this project+feature
    try:
        trace_result = await langfuse.trace.list(
            tags=[f"ae.project:{project_tag}", f"ae.feature:{feature}"],
            from_timestamp=from_ts,
            to_timestamp=now,
            limit=50,
            page=1,
            fields="core",
        )
        scoped_trace_ids = {
            getattr(t, "id", None) for t in (trace_result.data or [])
            if getattr(t, "id", None) is not None
        }
    except Exception as exc:
        logger.warning("get_system_prompt: trace.list error: %s", exc)
        raise HTTPException(status_code=503, detail=f"Langfuse unavailable: {exc}")

    if not scoped_trace_ids:
        raise HTTPException(
            status_code=404,
            detail=f"No traces found for project='{project}' feature='{feature}' in the last 7 days",
        )

    # Step 2: fetch recent observations; filter to scoped traces
    # langfuse 4.x: page param removed; fields="core,io" required for input field.
    try:
        obs_result = await langfuse.observations.get_many(
            type="GENERATION",
            from_start_time=from_ts,
            to_start_time=now,
            fields="core,io",
            limit=100,
        )
    except Exception as exc:
        logger.warning("get_system_prompt: observations.get_many error: %s", exc)
        raise HTTPException(status_code=503, detail=f"Langfuse unavailable: {exc}")

    scoped_obs = [
        o for o in (obs_result.data or [])
        if getattr(o, "trace_id", None) in scoped_trace_ids
    ]
    if not scoped_obs:
        raise HTTPException(
            status_code=404,
            detail=f"No GENERATION observations found for project='{project}' feature='{feature}'",
        )

    # Use the most recent observation that has a system prompt in its input
    for obs in scoped_obs:
        raw_input = getattr(obs, "input", None)
        if raw_input is None:
            continue
        if isinstance(raw_input, str):
            try:
                raw_input = json.loads(raw_input)
            except (json.JSONDecodeError, ValueError):
                pass
        system_prompt = _extract_system_prompt(raw_input)
        if system_prompt:
            return {
                "system_prompt": system_prompt,
                "observation_id": str(getattr(obs, "id", "")),
                "source": "langfuse",
            }

    raise HTTPException(
        status_code=404,
        detail=f"Observations found but none contain a system message for project='{project}' feature='{feature}'",
    )

@router.get("", response_model=ActionItemListResponse)
async def list_action_items(
    project_id: Optional[str] = None,
    status: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
) -> ActionItemListResponse:
    """GET /action-items â€” list action items; project_id omitted returns all (admin view).

    project_id may be a UUID string or a project key (e.g. "demo-agent").
    status may be a single value or comma-separated list (e.g. "open" or "applied,dismissed,reverted").
    """
    resolved = await _resolve_project_id(pool, project_id)
    if project_id is not None and resolved is None:
        return ActionItemListResponse(items=[], total=0)
    statuses = [s.strip() for s in status.split(",") if s.strip()] if status else None
    rows = await get_action_items(pool, resolved, statuses)
    items = [_row_to_model(r) for r in rows]
    return ActionItemListResponse(items=items, total=len(items))

@router.get("/history")
async def list_action_item_history(
    project_id: Optional[str] = None,
    feature: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
) -> dict:
    """GET /action-items/history â€” audit log of all status transitions.

    MUST be registered before /{item_id} so FastAPI doesn't try to parse 'history'
    as a UUID (same ordering rule as eval-check).
    """
    resolved = await _resolve_project_id(pool, project_id)
    rows = await get_action_item_history(pool, resolved, feature)
    history = []
    for r in rows:
        scope = _parse_jsonb(r.get("scope"))
        payload = _parse_jsonb(r.get("payload"))
        history.append({
            "id": str(r["id"]),
            "action_item_id": str(r["action_item_id"]),
            "project_id": str(r["project_id"]) if r.get("project_id") else None,
            "kind": r["kind"],
            "feature": r.get("feature", ""),
            "from_status": r["from_status"],
            "to_status": r["to_status"],
            "changed_at": r["changed_at"].isoformat() if r.get("changed_at") else None,
            "payload": payload,
            "scope": scope,
        })
    return {"history": history}

@router.get("/{item_id}", response_model=ActionItemDetail)
async def get_action_item(
    item_id: uuid.UUID,
    project_id: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
) -> ActionItemDetail:
    """GET /action-items/{id} â€” fetch single action item with computed rationale.

    project_id may be a UUID string, a project key, or omitted.
    """
    resolved = await _resolve_project_id(pool, project_id)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found")

    base = _row_to_model(row)
    scope = _parse_jsonb(row.get("scope", {}))
    payload = _parse_jsonb(row.get("payload", {}))
    rationale = _compute_rationale(base.kind, scope, payload)
    required_score_name = f"aep-eval-{item_id}" if base.quality_risk != "none" else None
    return ActionItemDetail(**base.model_dump(), rationale=rationale, required_score_name=required_score_name)

@router.post("/{item_id}/apply", response_model=ApplyResult)
async def apply_action_item(
    item_id: uuid.UUID,
    project_id: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
    langfuse: AsyncLangfuseAPI = Depends(get_langfuse),
) -> ApplyResult:
    """POST /action-items/{id}/apply â€” apply an action item with eval-gate enforcement (AI-03).

    quality_risk != 'none': requires Langfuse eval score aep-eval-{id} >= AEP_EVAL_THRESHOLD.
    Returns HTTP 422 if eval gate not passed (D-07).
    Phase 4 will wire the actual LiteLLM config push; Phase 3 marks status 'applied' as stub.
    """
    resolved = await _resolve_project_id(pool, project_id)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found")

    if row["status"] != "open":
        raise HTTPException(
            status_code=409,
            detail=f"Action item already resolved (status={row['status']})",
        )

    quality_risk = row.get("quality_risk", "none")

    if quality_risk != "none":
        threshold = _get_eval_threshold()
        gate_passed = await check_eval_gate(langfuse, str(item_id), threshold, pool=pool)
        if not gate_passed:
            raise HTTPException(
                status_code=422,
                detail={
                    "eval_status": "pending",
                    "required_score": f"aep-eval-{item_id}",
                    "threshold": threshold,
                },
            )

    # OPT-02: For model_downgrade items, verify candidate model has sufficient
    # production Langfuse scores before routing-table push (D-15, D-17).
    # MULTI-TENANCY (CLAUDE.md): observations.get_many() is tenant-blind.
    # Must scope via trace.list(tags=[ae.project:..., ae.feature:...]) first,
    # then filter candidate_obs to only observations in scoped_trace_ids.
    # Mirrors enable_cache.py canonical scoping pattern.
    if row.get("kind") == "model_downgrade":
        payload_data = _parse_jsonb(row.get("payload", {}))
        candidate_model = payload_data.get("candidate_model", "")
        scope_data = row.get("scope", {})
        feature = scope_data.get("feature", "") if isinstance(scope_data, dict) else ""
        project_id_val = row.get("project_id")
        min_sample = int(os.environ.get("MIN_SAMPLE_SIZE", "10"))
        eval_threshold = _get_eval_threshold()

        # If trigger-eval already produced a passing score (persisted in payload._eval_score),
        # honor it and skip the production-sample requirement. The check_eval_gate above already
        # confirmed pass; re-demanding N live candidate scores here double-gates and rejects items
        # whose candidate model has no production traffic yet, which is exactly when trigger-eval
        # exists. This keeps apply consistent with the dashboard eval-check gate.
        # B3: route through the freshness helper so a STALE durable score cannot
        # bypass the production-sample requirement.
        persisted = _fresh_durable_eval_score(payload_data, _get_eval_freshness_hours())
        if persisted is not None and persisted >= eval_threshold:
            min_sample = 0

        now_ts = datetime.now(timezone.utc)
        from_ts = now_ts - timedelta(hours=24)

        # Step 1: Scope to project+feature â€” collect scoped trace IDs.
        # observations.get_many() is tenant-blind; must filter through tagged trace IDs first.
        # B2: scope by the project KEY â€” the SDK tags traces with ae.project:<key>,
        # never the UUID. Scoping by the UUID returns zero traces and silently
        # defeats this production-score gate (mirrors the trigger_eval path).
        opt02_project_tag = str(project_id_val)
        try:
            async with pool.acquire() as _conn:
                _key_row = await _conn.fetchrow(
                    "SELECT key FROM projects WHERE id = $1", project_id_val
                )
            if _key_row and _key_row["key"]:
                opt02_project_tag = _key_row["key"]
        except Exception as _exc:  # noqa: BLE001 â€” tag resolution must not break apply
            logger.warning("apply_action_item: OPT-02 could not resolve project key: %s", _exc)
        try:
            trace_result = await langfuse.trace.list(
                tags=[f"ae.project:{opt02_project_tag}", f"ae.feature:{feature}"],
                from_timestamp=from_ts,
                to_timestamp=now_ts,
                limit=100,
                page=1,
                fields="core",
            )
            scoped_trace_ids = {
                getattr(t, "id", None) for t in (trace_result.data or [])
                if getattr(t, "id", None) is not None
            }
        except Exception as exc:
            logger.warning("apply_action_item: OPT-02 trace.list scope error: %s", exc)
            scoped_trace_ids = set()

        # Step 2: Fetch observations; filter to scoped traces + candidate model.
        # langfuse 4.x: page param removed; fields="core,model" for provided_model_name.
        try:
            obs_result = await langfuse.observations.get_many(
                type="GENERATION",
                from_start_time=from_ts,
                to_start_time=now_ts,
                fields="core,model",
                limit=100,
            )

            def _obs_model_name(obs) -> str:
                provided = getattr(obs, "provided_model_name", None)
                if isinstance(provided, str) and provided:
                    return provided
                model = getattr(obs, "model", None)
                return model if isinstance(model, str) else ""

            candidate_obs = [
                o for o in (obs_result.data or [])
                if _obs_model_name(o) == candidate_model
                and getattr(o, "trace_id", None) in scoped_trace_ids
            ]
        except Exception as exc:
            logger.warning("apply_action_item: OPT-02 observations fetch error: %s", exc)
            candidate_obs = []

        # Step 3: Collect scores for scoped candidate model observations.
        prod_scores: list[float] = []
        for obs in candidate_obs:
            try:
                sr = await langfuse.scores.get_many(
                    trace_id=obs.trace_id,
                    data_type="NUMERIC",
                    limit=10,
                    page=1,
                )
                prod_scores.extend(
                    float(s.value) for s in (sr.data or []) if s.value is not None
                )
            except Exception:
                pass

        mean_prod_score = sum(prod_scores) / len(prod_scores) if prod_scores else 0.0
        # Gate fails if: not enough samples OR (has samples but mean score below threshold).
        # Note: mean_score check only applies when prod_scores is non-empty â€” if there are
        # no scores but min_sample=0, we treat the gate as passed (useful for test environments).
        insufficient_samples = len(prod_scores) < min_sample
        below_threshold = len(prod_scores) > 0 and mean_prod_score < eval_threshold
        if insufficient_samples or below_threshold:
            raise HTTPException(
                status_code=422,
                detail={
                    "eval_status": "insufficient",
                    "sample_size": len(prod_scores),
                    "required": min_sample,
                    "mean_score": round(mean_prod_score, 4),
                    "threshold": eval_threshold,
                },
            )

    # Phase 4: delegate LiteLLM config push to Control Plane (CP-03)
    # Control Plane pushes payload to LiteLLM and marks status='applied' in Postgres atomically.
    # AIE does NOT call update_action_item_status directly â€” Control Plane owns the status update.
    #
    control_plane_url = os.environ.get("CONTROL_PLANE_URL", "http://localhost:8003")

    async with httpx.AsyncClient(base_url=control_plane_url, timeout=30.0) as cp_client:
        cp_resp = await cp_client.post(f"/action-items/{item_id}/apply")
    if cp_resp.status_code == 502:
        raise HTTPException(
            status_code=502,
            detail="Control Plane could not push to LiteLLM; action item not applied",
        )
    if cp_resp.status_code not in (200, 201):
        raise HTTPException(
            status_code=cp_resp.status_code,
            detail=f"Control Plane apply failed: {cp_resp.text}",
        )

    # B7: surface any Control Plane warning (e.g. gateway push rejected/unreachable
    # but the item was recorded as applied) so the dashboard never shows an
    # un-pushed optimization as silently live.
    cp_warn: Optional[str] = None
    try:
        cp_body = cp_resp.json()
        if isinstance(cp_body, dict):
            cp_warn = cp_body.get("warn")
    except Exception:  # noqa: BLE001 â€” a malformed CP body must not fail a successful apply
        cp_warn = None

    logger.info(
        "apply_action_item: item_id=%s applied via Control Plane (quality_risk=%s)%s",
        item_id, quality_risk, " WITH WARNING" if cp_warn else "",
    )
    return ApplyResult(id=item_id, status="applied", warn=cp_warn)

@router.post("/{item_id}/dismiss", response_model=ActionItemDetail)
async def dismiss_action_item(
    item_id: uuid.UUID,
    project_id: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
) -> ActionItemDetail:
    """POST /action-items/{id}/dismiss â€” mark action item dismissed.

    Refuses to dismiss an APPLIED item. Revert accepts status='applied' only, so
    dismissing a live item would move it out of the one state Revert will touch
    and strand its gateway config with no API path back (there is no un-apply).
    'open' and 'pending_eval' stay dismissible: rejecting a recommendation that is
    still awaiting evaluation is a legitimate operator action.
    """
    resolved = await _resolve_project_id(pool, project_id)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found")

    if row["status"] == "applied":
        raise HTTPException(
            status_code=409,
            detail=(
                "Action item is applied and its gateway config is live; "
                "revert it before dismissing."
            ),
        )

    old_status = row["status"]
    await update_action_item_status(pool, item_id, "dismissed")
    scope = _parse_jsonb(row.get("scope"))
    await record_action_item_history(
        pool, item_id, row.get("project_id"), row["kind"],
        scope.get("feature", "") if isinstance(scope, dict) else "",
        old_status, "dismissed",
        _parse_jsonb(row.get("payload")), scope,
    )
    row["status"] = "dismissed"
    logger.info("dismiss_action_item: item_id=%s dismissed", item_id)
    return ActionItemDetail(**_row_to_model(row).model_dump())

@router.post("/{item_id}/reopen", response_model=ActionItemDetail)
async def reopen_action_item(
    item_id: uuid.UUID,
    project_id: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
) -> ActionItemDetail:
    """POST /action-items/{id}/reopen â€” return a dismissed item to 'open'.

    Accepts status='dismissed' ONLY, which makes it safe by construction: an
    applied item can no longer become dismissed (see dismiss_action_item), so
    reopen can never resurrect a card whose gateway config is live.

    Guards against duplicates: if another item already occupies the same
    (project, kind, scope_hash) in a live status, reopening would create a second
    competing card for one recommendation. 409 in that case and let the newer item
    stand.
    """
    resolved = await _resolve_project_id(pool, project_id)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found")

    if row["status"] != "dismissed":
        raise HTTPException(
            status_code=409,
            detail=f"Action item status is '{row['status']}'; only 'dismissed' items can be reopened",
        )

    if await has_conflicting_live_item(
        pool, item_id, row.get("project_id"), row["kind"], row.get("scope_hash")
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "A newer action item already covers this scope; "
                "reopening would create a duplicate."
            ),
        )

    # update_action_item_status clears resolved_at for status='open'.
    await update_action_item_status(pool, item_id, "open")
    scope = _parse_jsonb(row.get("scope"))
    await record_action_item_history(
        pool, item_id, row.get("project_id"), row["kind"],
        scope.get("feature", "") if isinstance(scope, dict) else "",
        "dismissed", "open",
        _parse_jsonb(row.get("payload")), scope,
    )
    row["status"] = "open"
    row["resolved_at"] = None
    logger.info("reopen_action_item: item_id=%s reopened", item_id)
    return ActionItemDetail(**_row_to_model(row).model_dump())

@router.post("/{item_id}/revert", response_model=ActionItemDetail)
async def revert_action_item(
    item_id: uuid.UUID,
    project_id: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
) -> ActionItemDetail:
    """POST /action-items/{id}/revert â€” delegate config revert to Control Plane (mirrors apply).

    Calls CP /action-items/{id}/revert which reverses the actual gateway config
    (disables cache/compression/model-override), records history, and resets
    status to 'open' so the item can be re-applied.
    """
    resolved = await _resolve_project_id(pool, project_id)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found")

    if row["status"] != "applied":
        raise HTTPException(
            status_code=409,
            detail=f"Action item status is '{row['status']}'; expected 'applied'",
        )

    control_plane_url = os.environ.get("CONTROL_PLANE_URL", "http://localhost:8003")

    async with httpx.AsyncClient(base_url=control_plane_url, timeout=30.0) as cp_client:
        cp_resp = await cp_client.post(f"/action-items/{item_id}/revert")
    if cp_resp.status_code == 502:
        raise HTTPException(
            status_code=502,
            detail="Control Plane could not revert in LiteLLM; action item not reverted",
        )
    if cp_resp.status_code not in (200, 201):
        raise HTTPException(
            status_code=cp_resp.status_code,
            detail=f"Control Plane revert failed: {cp_resp.text}",
        )

    logger.info("revert_action_item: item_id=%s reverted via Control Plane", item_id)
    # Reload from Postgres â€” CP has updated the status (to 'open' for re-application)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found after revert")
    return ActionItemDetail(**_row_to_model(row).model_dump())

