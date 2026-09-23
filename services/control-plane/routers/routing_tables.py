"""Routing table push/revert endpoints — CP-01, CP-02.

POST /routing-tables  — push new routing table to LiteLLM and insert versioned row
GET  /routing-tables/versions — list all versions for a project
POST /routing-tables/{id}/revert — re-apply a prior version (D-03)

Versioning logic (from CONTEXT.md specifics):
  - New push: version = MAX(previous_version) + 1, active=True
  - Prior active row: active=False
  - Revert: fetch target version row, push its payload, set it active=True, others active=False

LiteLLM endpoint for routing table push:
  POST /model/new — adds/replaces a model in the routing table
  POST /model/update — update an existing model entry
  Phase 4 uses /model/new for all pushes (idempotent for the gateway)
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_litellm_client, get_session
from models.orm import RoutingTable
from models.schemas import RevertResponse, RoutingTableCreateRequest, RoutingTableResponse

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/routing-tables",
    tags=["routing-tables"],
)

_X_AEP_WARN = "postgres-sync-failed; config is live in gateway; retry or check /config/versions"


async def _next_version(session: AsyncSession, project_id: uuid.UUID) -> int:
    """Return the next version number for a project's routing table (MAX+1)."""
    result = await session.execute(
        select(RoutingTable.version)
        .where(RoutingTable.project_id == project_id)
        .order_by(RoutingTable.version.desc())
        .limit(1)
    )
    current_max = result.scalar_one_or_none()
    return (current_max or 0) + 1


@router.post("", response_model=RoutingTableResponse)
async def push_routing_table(
    body: RoutingTableCreateRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> RoutingTableResponse:
    """POST /routing-tables — push new routing table version to LiteLLM (CP-01, CP-02)."""
    if not body.project_id:
        raise HTTPException(status_code=400, detail="project_id required in request body")
    project_id = body.project_id

    # Step 1: Push to LiteLLM (D-01)
    try:
        resp = await litellm_client.post("/model/new", json=body.payload)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        logger.error("push_routing_table: litellm error status=%s", exc.response.status_code)
        raise HTTPException(status_code=502, detail=f"LiteLLM admin API error: {exc.response.status_code}")
    except httpx.RequestError as exc:
        logger.error("push_routing_table: litellm request error: %s", exc)
        raise HTTPException(status_code=502, detail=f"LiteLLM unreachable: {exc}")

    # Step 2: Versioned Postgres insert (D-02: warn on failure)
    new_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    try:
        # Deactivate prior active version
        await session.execute(
            update(RoutingTable)
            .where(RoutingTable.project_id == project_id, RoutingTable.active == True)  # noqa: E712
            .values(active=False)
        )
        new_version = await _next_version(session, project_id)
        new_row = RoutingTable(
            id=new_id,
            project_id=project_id,
            version=new_version,
            payload=body.payload,
            active=True,
            applied_at=now,
        )
        session.add(new_row)
        await session.commit()
    except Exception as exc:
        logger.error("push_routing_table: postgres-sync-failed: %s", exc)
        response.headers["X-AEP-Warn"] = _X_AEP_WARN
        return RoutingTableResponse(
            id=new_id,
            project_id=project_id,
            version=0,
            payload=body.payload,
            active=True,
            applied_at=now,
            status="applied",
        )

    return RoutingTableResponse(
        id=new_row.id,
        project_id=project_id,
        version=new_row.version,
        payload=new_row.payload,
        active=new_row.active,
        applied_at=new_row.applied_at,
        status="applied",
    )


@router.get("/versions")
async def list_routing_table_versions(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """GET /routing-tables/versions — list all routing table versions (CP-02)."""
    result = await session.execute(
        select(RoutingTable)
        .where(RoutingTable.project_id == project_id)
        .order_by(RoutingTable.version.desc())
    )
    rows = result.scalars().all()
    return [
        {
            "id": str(r.id),
            "version": r.version,
            "active": r.active,
            "applied_at": r.applied_at.isoformat() if r.applied_at else None,
            "payload": r.payload,
        }
        for r in rows
    ]


@router.post("/{version_id}/revert", response_model=RevertResponse)
async def revert_routing_table(
    version_id: uuid.UUID,
    project_id: uuid.UUID,
    response: Response,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
) -> RevertResponse:
    """POST /routing-tables/{id}/revert — re-apply a prior version (D-03).

    Revert = re-apply prior version's payload to LiteLLM (same push path as create).
    Sets the target version row active=True, all others active=False.
    """

    # Fetch the target version row (must belong to this project)
    result = await session.execute(
        select(RoutingTable).where(
            RoutingTable.id == version_id,
            RoutingTable.project_id == project_id,
        )
    )
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="Routing table version not found")

    # Step 1: Re-push to LiteLLM with prior payload (D-03, same path as create)
    try:
        resp = await litellm_client.post("/model/new", json=target.payload)
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        logger.error("revert_routing_table: litellm error: %s", exc.response.status_code)
        raise HTTPException(status_code=502, detail=f"LiteLLM admin API error: {exc.response.status_code}")
    except httpx.RequestError as exc:
        logger.error("revert_routing_table: litellm request error: %s", exc)
        raise HTTPException(status_code=502, detail=f"LiteLLM unreachable: {exc}")

    # Step 2: Set target row active=True, deactivate others (D-02: warn on Postgres failure)
    try:
        await session.execute(
            update(RoutingTable)
            .where(RoutingTable.project_id == project_id)
            .values(active=False)
        )
        target.active = True
        target.applied_at = datetime.now(timezone.utc)
        await session.commit()
    except Exception as exc:
        logger.error("revert_routing_table: postgres-sync-failed: %s", exc)
        response.headers["X-AEP-Warn"] = _X_AEP_WARN

    return RevertResponse(
        id=target.id,
        version=target.version,
        status="reverted",
    )
