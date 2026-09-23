"""Agent registry endpoints.

GET  /agents?project_id=UUID  — list agents for a project
POST /agents/upsert            — create or update agent by (project_id, key)
                                 Called by gateway on first LLM call per agent.
                                 Requires X-AEP-Master-Key (gateway already has LITELLM_MASTER_KEY).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_litellm_client, get_session, require_master_key
from models.orm import Agent, Project
from routers.discovery import RegisterAgent, _predict_roi_baseline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agents", tags=["agents"])


class AgentItem(BaseModel):
    id: uuid.UUID
    project_id: Optional[uuid.UUID]
    key: str
    name: str
    system_prompt: Optional[str]
    model: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]


class AgentUpsertRequest(BaseModel):
    project_key: str          # ae.project tag value (key, not UUID)
    agent_key: str            # ae.feature tag value
    name: Optional[str] = None
    system_prompt: Optional[str] = None
    model: Optional[str] = None


@router.get("", response_model=list[AgentItem])
async def list_agents(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> list[AgentItem]:
    """GET /agents?project_id=UUID — list all agents for a project."""
    result = await session.execute(
        select(Agent).where(Agent.project_id == project_id).order_by(Agent.key)
    )
    rows = result.scalars().all()
    return [AgentItem(
        id=row.id,
        project_id=row.project_id,
        key=row.key,
        name=row.name,
        system_prompt=row.system_prompt,
        model=row.model,
        created_at=row.created_at,
        updated_at=row.updated_at,
    ) for row in rows]


@router.post("/upsert", response_model=AgentItem)
async def upsert_agent(
    req: AgentUpsertRequest,
    session: AsyncSession = Depends(get_session),
    litellm_client = Depends(get_litellm_client),
    _master: None = Depends(require_master_key),
) -> AgentItem:
    """POST /agents/upsert — create or update agent by (project_key, agent_key).

    Idempotent and concurrency-safe. Called by the gateway registration hook on
    the first call per agent; the gateway may fire duplicate requests
    concurrently, so we rely on an atomic INSERT ... ON CONFLICT DO UPDATE keyed
    on the uq_agents_project_key constraint instead of a check-then-insert
    (which races and violates the unique constraint).
    Only updates name / system_prompt / model when a non-empty value is provided.
    """
    # Resolve project key → UUID. Atomic upsert avoids a race when concurrent
    # requests both try to auto-create the same project.
    proj_stmt = (
        pg_insert(Project)
        .values(id=uuid.uuid4(), key=req.project_key, name=req.project_key)
        .on_conflict_do_nothing(index_elements=["key"])
    )
    await session.execute(proj_stmt)
    proj_result = await session.execute(
        select(Project).where(Project.key == req.project_key)
    )
    project = proj_result.scalar_one()

    # Atomic upsert on (project_id, key). COALESCE(NULLIF(...)) keeps the
    # existing value when the incoming field is null/empty.
    insert_stmt = pg_insert(Agent).values(
        id=uuid.uuid4(),
        project_id=project.id,
        key=req.agent_key,
        name=req.name or req.agent_key,
        system_prompt=req.system_prompt or None,
        model=req.model or None,
    )
    upsert_stmt = insert_stmt.on_conflict_do_update(
        constraint="uq_agents_project_key",
        set_={
            "name": func.coalesce(
                func.nullif(insert_stmt.excluded.name, ""), Agent.name
            ),
            "system_prompt": func.coalesce(
                func.nullif(insert_stmt.excluded.system_prompt, ""),
                Agent.system_prompt,
            ),
            "model": func.coalesce(
                func.nullif(insert_stmt.excluded.model, ""), Agent.model
            ),
            "updated_at": datetime.now(timezone.utc),
        },
    ).returning(Agent.id)

    try:
        result = await session.execute(upsert_stmt)
        agent_id = result.scalar_one()
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("upsert_agent: db error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to upsert agent")

    agent = await session.get(Agent, agent_id)
    try:
        roi = await _predict_roi_baseline(
            litellm_client,
            RegisterAgent(name=req.name or req.agent_key, system_prompt=req.system_prompt, feature=req.agent_key, model=req.model),
            req.project_key,
        )
        await session.execute(
            Agent.__table__.update().where(Agent.id == agent_id).values(
                roi_status=roi.get("roi_status", "insufficient_evidence"),
                roi_human_minutes_per_task=roi.get("human_minutes_per_task"),
                roi_market_hourly_rate=roi.get("market_hourly_rate"),
                roi_market_currency=roi.get("market_currency"),
                roi_human_role=roi.get("human_role"),
                roi_geography=roi.get("geography"),
                roi_confidence=roi.get("confidence"),
                roi_evidence=roi.get("evidence"),
                roi_error=None,
                roi_evaluated_at=datetime.now(timezone.utc),
            )
        )
        await session.commit()
        agent = await session.get(Agent, agent_id)
    except Exception as exc:
        logger.warning("upsert_agent: ROI baseline unavailable for %s/%s: %s", req.project_key, req.agent_key, exc)
    logger.info(
        "upsert_agent: project=%s key=%s", req.project_key, req.agent_key
    )

    return AgentItem(
        id=agent.id,
        project_id=agent.project_id,
        key=agent.key,
        name=agent.name,
        system_prompt=agent.system_prompt,
        model=agent.model,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )
