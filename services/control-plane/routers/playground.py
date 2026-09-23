"""Playground workflow endpoints — durable storage for the dashboard
"Upload your agent" feature (replaces browser localStorage).

GET    /playground/workflows              — list all saved workflows, newest first.
POST   /playground/workflows              — create or update a workflow (upsert).
DELETE /playground/workflows/{storage_id} — remove a saved workflow.

Global scope: no project FK, every dashboard user sees every workflow. This is
app state, NOT gateway config — so there is no LiteLLM push and no eval gate here
(unlike budgets/routing/cache/compression). Endpoints rely on network isolation
for auth, consistent with the other read-mostly CP routers (e.g. GET /projects).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_session
from models.orm import PlaygroundWorkflow

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/playground/workflows", tags=["playground"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(value: str) -> str:
    slug = _SLUG_RE.sub("-", (value or "").strip().lower()).strip("-")
    return slug or "custom-workflow"


class WorkflowItem(BaseModel):
    """Wire shape mirrors the dashboard's StoredAgentDoc (camelCase on purpose)."""

    storageId: str
    savedAt: str
    doc: dict


class WorkflowSaveRequest(BaseModel):
    project: str
    doc: dict
    # When present the caller is editing an existing workflow (overwrite in place);
    # when absent a new, unique storage_id is derived from the doc.
    storageId: Optional[str] = None


def _to_item(row: PlaygroundWorkflow) -> WorkflowItem:
    saved = row.saved_at or datetime.now(timezone.utc)
    return WorkflowItem(storageId=row.storage_id, savedAt=saved.isoformat(), doc=row.doc)


async def _unique_storage_id(session: AsyncSession, base: str) -> str:
    """Return `base`, or `base-2`, `base-3`, … avoiding existing ids.

    Mirrors the dashboard's previous localStorage uniqueStorageId behaviour.
    """
    result = await session.execute(
        select(PlaygroundWorkflow.storage_id).where(
            or_(
                PlaygroundWorkflow.storage_id == base,
                PlaygroundWorkflow.storage_id.like(f"{base}-%"),
            )
        )
    )
    taken = set(result.scalars().all())
    if base not in taken:
        return base
    i = 2
    while f"{base}-{i}" in taken:
        i += 1
    return f"{base}-{i}"


@router.get("", response_model=list[WorkflowItem])
async def list_workflows(session: AsyncSession = Depends(get_session)) -> list[WorkflowItem]:
    """GET /playground/workflows — all saved workflows, newest first."""
    result = await session.execute(
        select(PlaygroundWorkflow).order_by(PlaygroundWorkflow.saved_at.desc())
    )
    return [_to_item(row) for row in result.scalars().all()]


@router.post("", response_model=WorkflowItem)
async def save_workflow(
    req: WorkflowSaveRequest,
    session: AsyncSession = Depends(get_session),
) -> WorkflowItem:
    """POST /playground/workflows — create (new unique id) or update (by storageId)."""
    if not req.project.strip():
        raise HTTPException(status_code=422, detail="project is required")
    if not isinstance(req.doc, dict) or not req.doc:
        raise HTTPException(status_code=422, detail="doc is required")

    base = _slugify(str(req.doc.get("id") or req.project))
    storage_id = req.storageId or await _unique_storage_id(session, base)

    now = datetime.now(timezone.utc)
    insert_stmt = pg_insert(PlaygroundWorkflow).values(
        storage_id=storage_id,
        project=req.project,
        doc=req.doc,
        saved_at=now,
        updated_at=now,
    )
    # Upsert: editing an existing workflow overwrites its doc/project but keeps
    # the original saved_at as the creation time; updated_at tracks the edit.
    upsert_stmt = insert_stmt.on_conflict_do_update(
        index_elements=["storage_id"],
        set_={
            "project": insert_stmt.excluded.project,
            "doc": insert_stmt.excluded.doc,
            "updated_at": now,
        },
    ).returning(PlaygroundWorkflow)

    try:
        result = await session.execute(upsert_stmt)
        row = result.scalar_one()
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("save_workflow: db error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to save workflow")

    logger.info("save_workflow: storage_id=%s project=%s", storage_id, req.project)
    return _to_item(row)


@router.delete("/{storage_id}", status_code=204)
async def delete_workflow(
    storage_id: str,
    session: AsyncSession = Depends(get_session),
) -> None:
    """DELETE /playground/workflows/{storage_id} — idempotent removal."""
    try:
        await session.execute(
            delete(PlaygroundWorkflow).where(PlaygroundWorkflow.storage_id == storage_id)
        )
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("delete_workflow: db error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to delete workflow")
    logger.info("delete_workflow: storage_id=%s", storage_id)
