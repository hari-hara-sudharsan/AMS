"""Virtual key creation endpoint — GW-02-api (D-14).

POST /projects/{project_id}/virtual-keys
  Calls LiteLLM POST /key/generate with max_budget, budget_duration, metadata.tags.
  Returns the generated virtual key from LiteLLM response.

This completes GW-02 deferred from Phase 1 (D-14, 01-CONTEXT.md deferral note).
"""
from __future__ import annotations

import logging
import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_litellm_client, get_session
from models.schemas import VirtualKeyCreateRequest, VirtualKeyCreateResponse

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/projects",
    tags=["virtual-keys"],
)


@router.post("/{project_id}/virtual-keys", response_model=VirtualKeyCreateResponse, status_code=201)
async def create_virtual_key(
    project_id: uuid.UUID,
    body: VirtualKeyCreateRequest,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> VirtualKeyCreateResponse:
    """POST /projects/{id}/virtual-keys — create LiteLLM virtual key for a project (GW-02-api).

    Calls LiteLLM POST /key/generate with:
      max_budget: float (daily budget limit in USD)
      budget_duration: str ("1d", "7d", "30d")
      metadata.tags: list of ae.* tag strings

    Returns the generated virtual key (sk-...) from LiteLLM response.
    The key is scoped to the project via metadata.tags.
    """
    litellm_payload = {
        "max_budget": body.max_budget,
        "budget_duration": body.budget_duration,
        "metadata": {
            "tags": body.tags,
            "project_id": str(project_id),
        },
    }

    try:
        resp = await litellm_client.post("/key/generate", json=litellm_payload)
        resp.raise_for_status()
        litellm_data = resp.json()
    except httpx.HTTPStatusError as exc:
        logger.error(
            "create_virtual_key: litellm error status=%s body=%s",
            exc.response.status_code,
            exc.response.text,
        )
        raise HTTPException(
            status_code=502,
            detail=f"LiteLLM admin API error: {exc.response.status_code}",
        )
    except httpx.RequestError as exc:
        logger.error("create_virtual_key: litellm request error: %s", exc)
        raise HTTPException(status_code=502, detail=f"LiteLLM unreachable: {exc}")

    # LiteLLM /key/generate response: {"key": "sk-...", "max_budget": ..., "expires": ...}
    virtual_key = litellm_data.get("key") or litellm_data.get("api_key", "")
    if not virtual_key:
        logger.error("create_virtual_key: litellm response missing 'key' field: %s", litellm_data)
        raise HTTPException(status_code=502, detail="LiteLLM response missing virtual key")

    logger.info(
        "create_virtual_key: virtual key created for project_id=%s max_budget=%s",
        project_id, body.max_budget,
    )
    return VirtualKeyCreateResponse(
        virtual_key=virtual_key,
        max_budget=body.max_budget,
        budget_duration=body.budget_duration,
    )
