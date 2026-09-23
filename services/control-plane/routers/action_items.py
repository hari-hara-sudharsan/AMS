"""Action item apply/revert endpoints — CP-03.

POST /action-items/{id}/apply  — push item payload to LiteLLM and mark 'applied'
POST /action-items/{id}/revert — push item payload again and mark 'reverted' (D-03)

Atomicity model (D-01, D-02):
  Step 1: Load ActionItem from Postgres. 404 if missing; 409 if not 'open'/'applied'.
  Step 2: POST item.payload to LiteLLM admin API.
          On LiteLLM failure: raise 502 — do NOT update Postgres.
  Step 3: Update action item status in Postgres.
          On Postgres failure: return 200 + X-AEP-Warn header.

CRITICAL (Pitfall 6): Control Plane does NOT enforce the eval gate.
The eval gate is enforced by AIE's /action-items/{id}/apply endpoint BEFORE
it calls this endpoint. Adding eval gate here would double-check and add
unnecessary Langfuse dependency to the Control Plane.

Multi-tenancy: the org-level key is tenant-scoped, not project-scoped.
project_id is carried on the action item itself (item.project_id) — not on the token.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

import feature_settings as fs
from deps import get_litellm_client, get_session
from models.orm import ActionItem, ActionItemHistory
from models.schemas import ApplyActionItemResponse, RevertActionItemResponse


class ApplyOverrides(BaseModel):
    max_budget: Optional[float] = None

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/action-items",
    tags=["action-items"],
)

_X_AEP_WARN = "postgres-sync-failed; config is live in gateway; retry or check /config/versions"


async def _record_history(
    session: AsyncSession,
    item: ActionItem,
    from_status: str,
    to_status: str,
) -> None:
    scope = item.scope or {}
    history = ActionItemHistory(
        action_item_id=item.id,
        project_id=item.project_id,
        kind=item.kind,
        feature=scope.get("feature") if isinstance(scope, dict) else None,
        from_status=from_status,
        to_status=to_status,
        payload=item.payload,
        scope=item.scope,
    )
    session.add(history)


async def _resolve_project_key(session: AsyncSession, project_id: uuid.UUID | None) -> str:
    """Resolve projects.key for gateway in-memory pushes.

    Gateway hooks key their dicts by tags["ae.project"], which carries the
    project *key* (e.g. "retail-banking") — never the UUID. Pushing the UUID
    makes the setting silently inert. Fall back to the UUID string only if the
    project row is missing so the push still succeeds.
    """
    if project_id is None:
        return ""
    try:
        result = await session.execute(
            text("SELECT key FROM projects WHERE id = :p"), {"p": project_id}
        )
        key = result.scalar_one_or_none()
    except Exception as exc:
        logger.warning("_resolve_project_key: lookup failed for %s: %s", project_id, exc)
        key = None
    if isinstance(key, str) and key:
        return key
    return str(project_id)


async def _load_item(
    session: AsyncSession,
    item_id: uuid.UUID,
    project_id: uuid.UUID | None,
    required_status: str,
) -> ActionItem:
    """Load ActionItem, enforce project scope and expected status.

    project_id=None means a trusted service caller (the env-recognized service
    credential, e.g. AIE -> CP apply): scope is not restricted to one project,
    because AIE has already enforced multi-tenancy and the eval gate upstream.
    """
    conditions = [ActionItem.id == item_id]
    if project_id is not None:
        conditions.append(
            (ActionItem.project_id == project_id) | (ActionItem.project_id.is_(None))
        )
    result = await session.execute(select(ActionItem).where(*conditions))
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Action item not found")
    if item.status != required_status:
        raise HTTPException(
            status_code=409,
            detail=f"Action item status is '{item.status}'; expected '{required_status}'",
        )
    return item


@router.post("/{item_id}/apply", response_model=ApplyActionItemResponse)
async def apply_action_item(
    item_id: uuid.UUID,
    response: Response,
    overrides: Optional[ApplyOverrides] = None,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> ApplyActionItemResponse:
    """POST /action-items/{id}/apply — push payload to LiteLLM, mark 'applied' (CP-03).

    Atomicity: LiteLLM-first compensate (D-01/D-02).
    project_id is taken from the auth token — not a query param.
    NOTE: Eval gate is enforced upstream by AIE — not checked here (Pitfall 6).
    Optional body: {max_budget: float} overrides the computed value from the action item payload.
    """
    # project_id is None for the trusted service credential (env AEP_API_KEY),
    # which AIE uses for cross-project applies; a per-project key restricts scope.
    # Org-level key: project_id is carried on the action item itself, not the token.
    # Pass None so _load_item skips the project scope filter (item.project_id is authoritative).
    item = await _load_item(session, item_id, None, required_status="open")

    if not item.payload:
        raise HTTPException(status_code=422, detail="Action item has no payload to push")

    # Step 1: Determine the LiteLLM admin endpoint from payload (CP-01).
    # Use .get() — NOT .pop() — to avoid mutating the ORM-tracked dict before session.commit().
    litellm_endpoint = item.payload.get("_litellm_endpoint")
    litellm_payload = {k: v for k, v in item.payload.items() if not k.startswith("_")}

    # Apply user-supplied overrides (e.g. user-edited max_budget for runaway_risk)
    if overrides and overrides.max_budget is not None:
        litellm_payload["max_budget"] = overrides.max_budget

    effective_project_id = item.project_id

    # enable_cache: scoped to (project, feature) — write to Postgres + push to gateway
    # in-memory dict via /internal/cache/update. Does not use the generic LiteLLM push.
    if item.kind == "enable_cache":
        new_status = await _apply_enable_cache(
            item=item,
            item_id=item_id,
            project_id=effective_project_id,
            session=session,
            litellm_client=litellm_client,
            enabled=True,
        )
        return ApplyActionItemResponse(id=item_id, status=new_status, litellm_response={}, warn=None)

    # prompt_compress: write to feature_compression_settings + push to gateway
    # in-memory dict via /internal/compression/update.
    if item.kind == "prompt_compress":
        new_status = await _apply_enable_compression(
            item=item,
            item_id=item_id,
            project_id=effective_project_id,
            session=session,
            litellm_client=litellm_client,
            enabled=True,
        )
        return ApplyActionItemResponse(id=item_id, status=new_status, litellm_response={}, warn=None)

    # model_downgrade: write to feature_model_overrides + push to gateway
    # in-memory dict via /internal/model-override/update.
    # smart_routing reuses the same channel: payload.candidate_model is the
    # "route:quality" sentinel, which gateway hook 3 translates into
    # metadata.route_mode="quality" (quality router) instead of pinning a model.
    if item.kind in ("model_downgrade", "smart_routing"):
        new_status = await _apply_model_override(
            item=item,
            item_id=item_id,
            project_id=effective_project_id,
            session=session,
            litellm_client=litellm_client,
            enabled=True,
        )
        return ApplyActionItemResponse(id=item_id, status=new_status, litellm_response={}, warn=None)

    litellm_response: dict = {}
    push_warn: str | None = None
    if litellm_endpoint:
        # Only push to LiteLLM when the payload explicitly declares an endpoint.
        # Informational items (untagged_spend, governance_gap, etc.) have no _litellm_endpoint
        # and should not attempt a gateway config push.
        #
        # GRACEFUL DEGRADATION: the production gateway is a managed/declarative
        # LiteLLM deployment (config baked into proxy_config), so hot admin
        # config pushes may be rejected (4xx) or the gateway may be unreachable.
        # In that case we still record the action item as applied so the
        # optimization workflow completes, and surface a warning rather than
        # failing the whole operation. The recommendation is tracked; the live
        # gateway config is owned declaratively.
        try:
            resp = await litellm_client.post(litellm_endpoint, json=litellm_payload)
            resp.raise_for_status()
            litellm_response = resp.json()
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:300]
            logger.warning(
                "apply_action_item: litellm push rejected status=%s body=%s item_id=%s "
                "— marking applied with warning (managed gateway may not support this push)",
                exc.response.status_code, body, item_id,
            )
            push_warn = f"gateway push not applied (LiteLLM {exc.response.status_code}); item recorded as applied"
            litellm_response = {"skipped": True, "status_code": exc.response.status_code}
        except httpx.RequestError as exc:
            logger.warning(
                "apply_action_item: litellm unreachable (%s) item_id=%s "
                "— marking applied with warning",
                exc, item_id,
            )
            push_warn = "gateway unreachable; item recorded as applied (config not pushed live)"
            litellm_response = {"skipped": True, "error": str(exc)[:200]}
    else:
        logger.info("apply_action_item: item_id=%s has no _litellm_endpoint — skipping gateway push", item_id)

    # Step 2: Update status in Postgres (D-02: warn on failure)
    warn: str | None = push_warn
    try:
        await _record_history(session, item, from_status="open", to_status="applied")
        item.status = "applied"
        item.resolved_at = datetime.now(timezone.utc)
        await session.commit()
    except Exception as exc:
        logger.error("apply_action_item: postgres-sync-failed: %s", exc)
        response.headers["X-AEP-Warn"] = _X_AEP_WARN
        warn = _X_AEP_WARN
    if push_warn:
        response.headers["X-AEP-Warn"] = push_warn

    logger.info("apply_action_item: item_id=%s applied", item_id)
    return ApplyActionItemResponse(
        id=item_id,
        status="applied",
        litellm_response=litellm_response,
        warn=warn,
    )


async def _apply_enable_cache(
    item: ActionItem,
    item_id: uuid.UUID,
    project_id: uuid.UUID,
    session: AsyncSession,
    litellm_client: httpx.AsyncClient,
    enabled: bool,
) -> str:
    """Handle enable_cache apply/revert: upsert feature_cache_settings + push to gateway.

    Returns the new status string ("applied" or "open") so callers can build their own response.
    """
    scope_data = item.scope or {}
    feature = scope_data.get("feature", "")
    cache_params = (item.payload or {}).get("cache_params", {})
    similarity_threshold = float(cache_params.get("similarity_threshold", 0.92))
    ttl = int(cache_params.get("ttl", 3600))

    # 1. Upsert feature_cache_settings in Postgres (shared with POST /cache/toggle)
    await fs.upsert_cache_settings(
        session, project_id=project_id, feature=feature, enabled=enabled,
        similarity_threshold=similarity_threshold, ttl=ttl,
    )

    # 2. Update action item status
    old_status = item.status
    new_status = "applied" if enabled else "open"
    await _record_history(session, item, from_status=old_status, to_status="applied" if enabled else "reverted")
    item.status = new_status
    item.resolved_at = datetime.now(timezone.utc) if enabled else None

    try:
        await session.commit()
    except Exception as exc:
        logger.error("_apply_enable_cache: postgres commit failed: %s", exc)
        raise HTTPException(status_code=500, detail="Postgres commit failed")

    # 3. Push to gateway in-memory dict via /internal/cache/update
    # Gateway URL comes from LITELLM_URL env var (same as litellm_client base_url).
    # Failure is non-fatal — gateway recovers from Postgres on next restart.
    # Push the project *key* (not UUID) — gateway hooks look up by ae.project tag.
    project_key = await _resolve_project_key(session, project_id)
    try:
        await litellm_client.post(
            "/internal/cache/update",
            json={
                "project": project_key,
                "feature": feature,
                "enabled": enabled,
                "similarity_threshold": similarity_threshold,
                "ttl": ttl,
            },
        )
        logger.info(
            "_apply_enable_cache: gateway push ok project=%s feature=%s enabled=%s",
            project_id, feature, enabled,
        )
    except Exception as exc:
        logger.warning(
            "_apply_enable_cache: gateway push failed (recovers on restart): %s", exc
        )

    return new_status


async def _apply_enable_compression(
    item: ActionItem,
    item_id: uuid.UUID,
    project_id: uuid.UUID,
    session: AsyncSession,
    litellm_client: httpx.AsyncClient,
    enabled: bool,
) -> str:
    """Handle prompt_compress apply/revert: upsert feature_compression_settings + push to gateway.

    Returns the new status string ("applied" or "open").
    """
    scope_data = item.scope or {}
    feature = scope_data.get("feature", "")

    prompt_hash = (item.payload or {}).get("prompt_hash", None)

    # 1. Upsert feature_compression_settings in Postgres (shared with POST /compression/toggle)
    await fs.upsert_compression_settings(
        session, project_id=project_id, feature=feature, enabled=enabled, prompt_hash=prompt_hash,
    )

    # 2. Update action item status
    old_status = item.status
    new_status = "applied" if enabled else "open"
    await _record_history(session, item, from_status=old_status, to_status="applied" if enabled else "reverted")
    item.status = new_status
    item.resolved_at = datetime.now(timezone.utc) if enabled else None

    try:
        await session.commit()
    except Exception as exc:
        logger.error("_apply_enable_compression: postgres commit failed: %s", exc)
        raise HTTPException(status_code=500, detail="Postgres commit failed")

    # 3. Push to gateway in-memory dict via /internal/compression/update (non-fatal if gateway down)
    # Push the project *key* (not UUID) — gateway hooks look up by ae.project tag.
    # Also forward the eval-time compressed system prompt (payload.compressed_system_preview,
    # produced by the AIE rule and quality-scored by the eval gate) so the gateway can
    # pre-warm its compression cache — the evaluated artifact is USED, not discarded,
    # and the first production request skips the compressor call entirely.
    project_key = await _resolve_project_key(session, project_id)
    push_body: dict = {"project": project_key, "feature": feature, "enabled": enabled}
    preview = (item.payload or {}).get("compressed_system_preview")
    if enabled and isinstance(preview, dict):
        original_text = preview.get("original_text") or ""
        compressed_text = preview.get("compressed_text") or ""
        if original_text and compressed_text:
            push_body.update(
                {
                    "original_text": original_text,
                    "compressed_text": compressed_text,
                    "compressed_tokens": int(preview.get("compressed_tokens") or 0),
                    "ratio": float(preview.get("ratio_achieved") or 0.5),
                }
            )
    try:
        await litellm_client.post(
            "/internal/compression/update",
            json=push_body,
        )
        logger.info(
            "_apply_enable_compression: gateway push ok project=%s feature=%s enabled=%s",
            project_id, feature, enabled,
        )
    except Exception as exc:
        logger.warning("_apply_enable_compression: gateway push failed (recovers on restart): %s", exc)

    return new_status


async def _apply_model_override(
    item: ActionItem,
    item_id: uuid.UUID,
    project_id: uuid.UUID,
    session: AsyncSession,
    litellm_client: httpx.AsyncClient,
    enabled: bool,
) -> str:
    """Handle model_downgrade / smart_routing apply/revert: upsert feature_model_overrides + push to gateway.

    For smart_routing, payload.candidate_model is the "route:quality" sentinel —
    stored as override_model; gateway hook 3 enables the quality router for the
    feature instead of pinning a model.

    Returns the new status string ("applied" or "open").
    """
    scope_data = item.scope or {}
    feature = scope_data.get("feature", "")
    payload_data = item.payload or {}
    override_model = payload_data.get("candidate_model", "tier-mid")

    usage_hash = (item.payload or {}).get("usage_hash", None)

    # 1. Upsert feature_model_overrides in Postgres
    await session.execute(
        text("""
            INSERT INTO feature_model_overrides (project_id, feature, override_model, enabled, usage_hash)
            VALUES (:p, :f, :model, :enabled, :uh)
            ON CONFLICT (project_id, feature)
            DO UPDATE SET override_model = :model, enabled = :enabled,
                          usage_hash = COALESCE(:uh, feature_model_overrides.usage_hash)
        """),
        {"p": project_id, "f": feature, "model": override_model, "enabled": enabled, "uh": usage_hash},
    )

    # 2. Update action item status
    old_status = item.status
    new_status = "applied" if enabled else "open"
    await _record_history(session, item, from_status=old_status, to_status="applied" if enabled else "reverted")
    item.status = new_status
    item.resolved_at = datetime.now(timezone.utc) if enabled else None

    try:
        await session.commit()
    except Exception as exc:
        logger.error("_apply_model_override: postgres commit failed: %s", exc)
        raise HTTPException(status_code=500, detail="Postgres commit failed")

    # 3. Push to gateway in-memory dict via /internal/model-override/update (non-fatal if gateway down)
    # Push the project *key* (not UUID) — gateway hooks look up by ae.project tag.
    project_key = await _resolve_project_key(session, project_id)
    try:
        await litellm_client.post(
            "/internal/model-override/update",
            json={
                "project": project_key,
                "feature": feature,
                "enabled": enabled,
                "override_model": override_model if enabled else "",
            },
        )
        logger.info(
            "_apply_model_override: gateway push ok project=%s feature=%s model=%s enabled=%s",
            project_id, feature, override_model, enabled,
        )
    except Exception as exc:
        logger.warning("_apply_model_override: gateway push failed (recovers on restart): %s", exc)

    return new_status


def _inverse_payload(endpoint: str, payload: dict) -> dict:
    """Compute the inverse LiteLLM payload for a revert operation.

    enable_cache  → disable cache (cache_params.enabled = False)
    /key/generate → no clean inverse; skip push (caller handles)
    others        → no-op (informational items had no push)
    """
    if endpoint == "/model/update" and "cache_params" in payload:
        return {"cache_params": {**payload["cache_params"], "enabled": False}}
    return {}


@router.post("/{item_id}/revert", response_model=RevertActionItemResponse)
async def revert_action_item(
    item_id: uuid.UUID,
    response: Response,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> RevertActionItemResponse:
    """POST /action-items/{id}/revert — push inverse config to LiteLLM and reset to open.

    Resets status to 'open' (not 'reverted') so the item can be re-applied for testing.
    Pushes the inverse payload to LiteLLM when a clean inverse exists (e.g. cache disable).
    For budget items (/key/generate) no clean inverse is available — status reset only.
    """
    item = await _load_item(session, item_id, None, required_status="applied")

    if not item.payload:
        raise HTTPException(status_code=422, detail="Action item has no payload to revert")

    litellm_endpoint = item.payload.get("_litellm_endpoint")
    litellm_payload = {k: v for k, v in item.payload.items() if not k.startswith("_")}

    effective_project_id = item.project_id

    # enable_cache revert: disable in feature_cache_settings + push to gateway
    if item.kind == "enable_cache":
        new_status = await _apply_enable_cache(
            item=item,
            item_id=item_id,
            project_id=effective_project_id,
            session=session,
            litellm_client=litellm_client,
            enabled=False,
        )
        return RevertActionItemResponse(id=item_id, status=new_status, warn=None)

    # prompt_compress revert: disable in feature_compression_settings + push to gateway
    if item.kind == "prompt_compress":
        new_status = await _apply_enable_compression(
            item=item,
            item_id=item_id,
            project_id=effective_project_id,
            session=session,
            litellm_client=litellm_client,
            enabled=False,
        )
        return RevertActionItemResponse(id=item_id, status=new_status, warn=None)

    # model_downgrade / smart_routing revert: remove feature_model_overrides + push to gateway
    if item.kind in ("model_downgrade", "smart_routing"):
        new_status = await _apply_model_override(
            item=item,
            item_id=item_id,
            project_id=effective_project_id,
            session=session,
            litellm_client=litellm_client,
            enabled=False,
        )
        return RevertActionItemResponse(id=item_id, status=new_status, warn=None)

    # Step 1: Push inverse to LiteLLM when a clean inverse exists.
    if litellm_endpoint:
        inverse = _inverse_payload(litellm_endpoint, litellm_payload)
        if inverse:
            try:
                resp = await litellm_client.post(litellm_endpoint, json=inverse)
                resp.raise_for_status()
            except httpx.HTTPStatusError as exc:
                logger.error("revert_action_item: litellm error status=%s", exc.response.status_code)
                raise HTTPException(status_code=502, detail=f"LiteLLM admin API error: {exc.response.status_code}")
            except httpx.RequestError as exc:
                logger.error("revert_action_item: litellm request error: %s", exc)
                raise HTTPException(status_code=502, detail=f"LiteLLM unreachable: {exc}")
        else:
            logger.info("revert_action_item: item_id=%s no clean inverse for endpoint=%s — status reset only", item_id, litellm_endpoint)

    # Step 2: Reset to 'open' so item can be re-applied (D-02: warn on Postgres failure).
    warn: str | None = None
    try:
        await _record_history(session, item, from_status="applied", to_status="reverted")
        item.status = "open"
        item.resolved_at = None
        await session.commit()
    except Exception as exc:
        logger.error("revert_action_item: postgres-sync-failed: %s", exc)
        response.headers["X-AEP-Warn"] = _X_AEP_WARN
        warn = _X_AEP_WARN

    logger.info("revert_action_item: item_id=%s reverted and reset to open", item_id)
    return RevertActionItemResponse(id=item_id, status="open", warn=warn)
