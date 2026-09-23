"""Compression enrolment endpoint — OPT-03.

POST /compression/toggle — enable or disable LLMLingua-2 compression for ONE
(project, feature).

SCOPING (functional-gaps finding 15)
------------------------------------
The request already carried ``project_id`` + ``feature``, but the handler ignored both
and pushed an untargeted LiteLLM ``/model/update`` with ``aep_compress_enabled`` /
``aep_eval_cleared`` in ``litellm_params``, writing nothing to Postgres. The gateway's
live compression switch is the per-feature dict populated from
``feature_compression_settings`` — so the manual toggle never actually enrolled the
feature it named, and left no audit row.

It now goes through the same ``feature_settings`` writer the ``prompt_compress``
action-item apply path uses: upsert Postgres, then push the scoped change.

EVAL GATE: deliberately out of scope here. The previous handler set
``aep_eval_cleared = body.enabled`` — i.e. it self-certified the quality gate. That
flag is not written any more, so this endpoint no longer makes a quality claim it
cannot support. It remains an ungated operator override; the gate lives on AIE
``POST /action-items/{id}/apply``.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

import feature_settings as fs
from deps import get_litellm_client, get_session
from models.schemas import CompressionToggleRequest, CompressionToggleResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/compression", tags=["compression"])


@router.post("/toggle", response_model=CompressionToggleResponse)
async def toggle_compression(
    body: CompressionToggleRequest,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> CompressionToggleResponse:
    """POST /compression/toggle — enable/disable compression for one (project, feature)."""
    await fs.upsert_compression_settings(
        session,
        project_id=body.project_id,
        feature=body.feature,
        enabled=body.enabled,
    )
    try:
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("toggle_compression: postgres commit failed: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to persist compression setting")

    project_key = await fs.resolve_project_key(session, body.project_id)
    await fs.push_to_gateway(
        litellm_client,
        "/internal/compression/update",
        {
            "project": project_key,
            "feature": body.feature,
            "enabled": body.enabled,
        },
    )

    logger.info(
        "toggle_compression: project=%s feature=%s enabled=%s",
        project_key, body.feature, body.enabled,
    )
    return CompressionToggleResponse(
        status="applied", enabled=body.enabled, feature=body.feature
    )
