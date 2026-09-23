"""Project endpoints — list and upsert projects in Postgres.

GET  /projects         — no auth required (returns key/name, internal service).
                          Used by dashboard BFF to populate project selector.
POST /projects/upsert  — create or update a project by key (X-AEP-Master-Key).
                          Called by SDK at ae.init() so projects self-register.
"""
from __future__ import annotations

import os
import time
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_session, require_master_key
from feature_settings import read_feature_settings
from models.orm import Project

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectItem(BaseModel):
    id: uuid.UUID
    key: str
    name: str


class ProjectUpsertRequest(BaseModel):
    key: str                        # ae.project tag value (unique)
    name: Optional[str] = None      # display name; defaults to key
    tenant_id: Optional[uuid.UUID] = None


# /projects is on the dashboard hot path (project picker, fetched on every page
# load) and hits Azure Postgres. Cache the list in-process for a short TTL; the
# upsert path invalidates it so self-registered projects still appear promptly.
_PROJECTS_CACHE_TTL_SECONDS = float(os.environ.get("PROJECTS_CACHE_TTL_SECONDS", "60"))
_projects_cache: dict[str, object] = {"expires": 0.0, "items": []}


def _invalidate_projects_cache() -> None:
    _projects_cache["expires"] = 0.0


@router.get("", response_model=list[ProjectItem])
async def list_projects(session: AsyncSession = Depends(get_session)) -> list[ProjectItem]:
    """GET /projects — list all projects ordered by key (in-process TTL cache)."""
    if _projects_cache["expires"] > time.monotonic():  # type: ignore[operator]
        return list(_projects_cache["items"])  # type: ignore[arg-type]
    result = await session.execute(select(Project).order_by(Project.key))
    rows = result.scalars().all()
    items = [ProjectItem(id=row.id, key=row.key, name=row.name) for row in rows]
    _projects_cache["items"] = items
    _projects_cache["expires"] = time.monotonic() + _PROJECTS_CACHE_TTL_SECONDS
    return items


@router.post("/upsert", response_model=ProjectItem)
async def upsert_project(
    req: ProjectUpsertRequest,
    session: AsyncSession = Depends(get_session),
    _master: None = Depends(require_master_key),
) -> ProjectItem:
    """POST /projects/upsert — create or update a project by key.

    Idempotent and concurrency-safe. Called by the SDK at ae.init() so a project
    self-registers before any agent/trace references it. The SDK may fire
    duplicate requests concurrently (e.g. multiple agents in one process init at
    once), so we rely on an atomic INSERT ... ON CONFLICT DO UPDATE keyed on the
    unique `key` constraint instead of a check-then-insert (which races and
    violates projects_key_key). Only updates name / tenant_id when provided.
    """
    insert_stmt = pg_insert(Project).values(
        id=uuid.uuid4(),
        tenant_id=req.tenant_id,
        key=req.key,
        name=req.name or req.key,
    )
    upsert_stmt = insert_stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "name": func.coalesce(
                func.nullif(insert_stmt.excluded.name, ""), Project.name
            ),
            "tenant_id": func.coalesce(
                insert_stmt.excluded.tenant_id, Project.tenant_id
            ),
        },
    ).returning(Project.id)

    try:
        result = await session.execute(upsert_stmt)
        project_id = result.scalar_one()
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("upsert_project: db error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to upsert project")

    project = await session.get(Project, project_id)
    logger.info("upsert_project: project key=%s", req.key)

    _invalidate_projects_cache()  # a newly self-registered project must appear promptly
    return ProjectItem(id=project.id, key=project.key, name=project.name)


@router.get("/{project_id}/feature-settings")
async def get_feature_settings(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """GET /projects/{id}/feature-settings — current cache/compression/model-override state.

    Added for functional-gaps finding 15: no read path existed, so the dashboard's
    Settings -> Controls panel hardcoded its initial display (Off / 0.8 / 3600) and
    therefore always showed the wrong state — including a similarity default looser
    than the platform's 0.92.

    Reads Postgres, which is the source of truth: the apply path writes it before
    pushing to the gateway, and the gateway rebuilds its in-memory dicts from these
    tables on restart.

    Scoped by project_id. RLS is inert (migration 0011), so that filter is the only
    thing preventing cross-tenant reads.
    """
    return await read_feature_settings(session, project_id)
