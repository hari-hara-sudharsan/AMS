"""FastAPI dependency helpers for the Control Plane.

Centralised here to avoid circular imports between main.py and routers/*.
All routers import from this module. conftest.py patches via app.dependency_overrides.

Auth model: the control plane is self-hosted inside the org's network.
No per-request API key is required. The master key (X-AEP-Master-Key) guards
bootstrap/admin endpoints only (POST /projects/upsert, etc.).
"""
from __future__ import annotations

import logging
import os
from typing import AsyncGenerator

import httpx
from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

MASTER_KEY_HEADER = APIKeyHeader(name="X-AEP-Master-Key", auto_error=False)


async def get_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: yields one AsyncSession per request."""
    async with request.app.state.async_session_maker() as session:
        yield session


def get_litellm_client(request: Request) -> httpx.AsyncClient:
    """FastAPI dependency: shared httpx.AsyncClient for LiteLLM admin API."""
    return request.app.state.litellm_client


async def require_master_key(raw_key: str = Security(MASTER_KEY_HEADER)) -> None:
    """Validate X-AEP-Master-Key == LITELLM_MASTER_KEY env var.

    Used only by admin/bootstrap endpoints (POST /projects/upsert, etc.).
    """
    expected = os.environ.get("LITELLM_MASTER_KEY")
    if not raw_key or raw_key != expected:
        raise HTTPException(
            status_code=401,
            detail="X-AEP-Master-Key required for this endpoint",
        )
