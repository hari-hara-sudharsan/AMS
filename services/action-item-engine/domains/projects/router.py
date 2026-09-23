"""Project lookup endpoints (mounted at /projects).

  GET /
  GET /resolve
"""
from __future__ import annotations

import asyncpg
from db import get_all_project_keys
from deps import get_pool
from fastapi import APIRouter, Depends, HTTPException

projects_router = APIRouter(prefix="/projects", tags=["projects"])

@projects_router.get("")
async def list_projects(pool: asyncpg.Pool = Depends(get_pool)) -> dict:
    """Return all known project keys for the dashboard dropdown.

    Reflects whatever projects exist in Postgres, including those auto-seeded
    from Langfuse discovery.
    """
    from db import get_all_project_keys  # noqa: PLC0415

    keys = await get_all_project_keys(pool)
    return {"projects": keys}

@projects_router.get("/resolve")
async def resolve_project(key: str, pool: asyncpg.Pool = Depends(get_pool)) -> dict:
    """Resolve a project key to its UUID for dashboard control-plane proxy routes."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT id FROM projects WHERE key=$1", key)
    if not row:
        raise HTTPException(status_code=404, detail=f"Project key '{key}' not found")
    return {"project_id": str(row["id"])}

