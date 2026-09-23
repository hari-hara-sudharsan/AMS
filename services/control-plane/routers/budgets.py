"""Budget push endpoints — CP-01, CP-02.

POST /budgets  — push a budget to LiteLLM /key/generate and insert versioned Postgres row
GET  /budgets/versions — list all budget rows for a project

LiteLLM-first compensate model (D-01, D-02):
  Step 1: Call LiteLLM admin API. On failure: raise 502 (no DB write).
  Step 2: Insert Postgres row. On failure: return 200 + X-AEP-Warn header.

period -> LiteLLM budget_duration mapping:
  'day' -> '1d', 'week' -> '7d', 'month' -> '30d'
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_litellm_client, get_session
from models.orm import Budget
from models.schemas import BudgetCreateRequest, BudgetResponse

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/budgets",
    tags=["budgets"],
)

_PERIOD_TO_LITELLM = {"day": "1d", "week": "7d", "month": "30d"}
_X_AEP_WARN = "postgres-sync-failed; config is live in gateway; retry or check /config/versions"


@router.post("", response_model=BudgetResponse)
async def create_budget(
    body: BudgetCreateRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> BudgetResponse:
    """POST /budgets — push budget to LiteLLM and insert versioned Postgres row (CP-01, CP-02)."""
    if not body.project_id:
        raise HTTPException(status_code=400, detail="project_id required in request body")
    project_id = body.project_id
    budget_duration = _PERIOD_TO_LITELLM.get(body.period, "1d")

    # Step 1: Push to LiteLLM (live source of truth — D-01)
    litellm_payload: dict[str, Any] = {
        "max_budget": body.limit_usd,
        "budget_duration": budget_duration,
        "metadata": {"tags": [f"{body.scope_type}:{body.scope_value}"]},
    }
    try:
        resp = await litellm_client.post("/key/generate", json=litellm_payload)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        logger.error("create_budget: litellm error status=%s body=%s", exc.response.status_code, exc.response.text)
        raise HTTPException(status_code=502, detail=f"LiteLLM admin API error: {exc.response.status_code}")
    except httpx.RequestError as exc:
        logger.error("create_budget: litellm request error: %s", exc)
        raise HTTPException(status_code=502, detail=f"LiteLLM unreachable: {exc}")

    # Step 2: Insert versioned Postgres row (D-02: warn on failure, don't raise)
    budget_id = uuid.uuid4()
    budget_row = Budget(
        id=budget_id,
        project_id=project_id,
        scope_type=body.scope_type,
        scope_value=body.scope_value,
        limit_usd=body.limit_usd,
        period=body.period,
        action=body.action,
    )
    session.add(budget_row)
    try:
        await session.commit()
    except Exception as exc:
        logger.error("create_budget: postgres-sync-failed after litellm push: %s", exc)
        response.headers["X-AEP-Warn"] = _X_AEP_WARN
        return BudgetResponse(
            id=budget_id,
            project_id=project_id,
            scope_type=body.scope_type,
            scope_value=body.scope_value,
            limit_usd=body.limit_usd,
            period=body.period,
            action=body.action,
            status="applied",
        )

    logger.info("create_budget: budget id=%s applied for project=%s", budget_id, project_id)
    return BudgetResponse(
        id=budget_row.id,
        project_id=project_id,
        scope_type=budget_row.scope_type,
        scope_value=budget_row.scope_value,
        limit_usd=float(budget_row.limit_usd),
        period=budget_row.period,
        action=budget_row.action,
        status="applied",
    )


@router.get("/versions")
async def list_budget_versions(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """GET /budgets/versions — list all budget rows for a project (CP-02)."""
    result = await session.execute(
        select(Budget)
        .where(Budget.project_id == project_id)
        .order_by(Budget.created_at.desc())
    )
    rows = result.scalars().all()
    return [
        {
            "id": str(r.id),
            "project_id": str(r.project_id),
            "scope_type": r.scope_type,
            "scope_value": r.scope_value,
            "limit_usd": float(r.limit_usd) if r.limit_usd is not None else None,
            "period": r.period,
            "action": r.action,
        }
        for r in rows
    ]
