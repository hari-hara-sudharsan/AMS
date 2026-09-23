"""Semantic-cache enrolment endpoint — CP-01.

POST /cache/toggle — enrol or un-enrol ONE (project, feature) in the semantic cache.

SCOPING (functional-gaps finding 15)
------------------------------------
This endpoint used to accept only ``{enabled, similarity_threshold, ttl}`` and push an
untargeted LiteLLM ``/model/update``. That had two consequences: a single operator's
toggle changed cache behaviour for EVERY tenant, and nothing was written to Postgres at
all (``feature_cache_settings`` is keyed ``(project_id, feature)``, which the request
had no fields for) — so the manual path left no audit row and the gateway lost the
setting on restart.

It now takes ``project_id`` + ``feature`` and goes through the same
``feature_settings`` writer the ``enable_cache`` action-item apply path uses:
upsert Postgres, then push the scoped change to the gateway.

CACHE SUPPRESSION: the removed ``/model/update`` push carried
``cache_kwargs {no-cache, no-store}``. That channel is now redundant for completion
calls — ``gateway/hooks/cache_control_hook.py`` injects no-cache/no-store for every
(project, feature) that is NOT enrolled, so un-enrolling IS the suppression. Known
residual: non-completion calls (e.g. embeddings) return early in that hook and were
never scoped by it, so they no longer receive a global suppression either. Those calls
are unpoliced on the cache path generally; closing that is separate work.

EVAL GATE: deliberately out of scope here. This endpoint remains an ungated operator
override; the gate lives on AIE ``POST /action-items/{id}/apply``.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

import feature_settings as fs
from deps import get_litellm_client, get_session
from models.schemas import CacheToggleRequest, CacheToggleResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/cache", tags=["cache"])


@router.post("/toggle", response_model=CacheToggleResponse)
async def toggle_cache(
    body: CacheToggleRequest,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> CacheToggleResponse:
    """POST /cache/toggle — enrol/un-enrol one (project, feature) in the semantic cache."""
    threshold = (
        body.similarity_threshold
        if body.similarity_threshold is not None
        else fs.DEFAULT_SIMILARITY_THRESHOLD
    )
    ttl = body.ttl if body.ttl is not None else fs.DEFAULT_TTL_SECONDS

    await fs.upsert_cache_settings(
        session,
        project_id=body.project_id,
        feature=body.feature,
        enabled=body.enabled,
        similarity_threshold=threshold,
        ttl=ttl,
    )
    try:
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("toggle_cache: postgres commit failed: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to persist cache setting")

    # Gateway keys its dicts by project KEY, never the UUID.
    project_key = await fs.resolve_project_key(session, body.project_id)
    await fs.push_to_gateway(
        litellm_client,
        "/internal/cache/update",
        {
            "project": project_key,
            "feature": body.feature,
            "enabled": body.enabled,
            "similarity_threshold": threshold,
            "ttl": ttl,
        },
    )

    logger.info(
        "toggle_cache: project=%s feature=%s enabled=%s threshold=%.2f ttl=%d",
        project_key, body.feature, body.enabled, threshold, ttl,
    )
    return CacheToggleResponse(status="applied", enabled=body.enabled, feature=body.feature)
