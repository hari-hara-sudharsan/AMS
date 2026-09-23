"""FastAPI dependency helpers for the Action-Item Engine.

Centralised here to avoid circular imports between main.py and routers/*.
Both main.py and routers import from this module; conftest.py patches these
functions in app.dependency_overrides.
"""
from __future__ import annotations

import asyncpg
import httpx
from fastapi import HTTPException, Request
from langfuse.api import AsyncLangfuseAPI


def get_langfuse(request: Request) -> AsyncLangfuseAPI:
    """FastAPI dependency: shared AsyncLangfuseAPI client."""
    return request.app.state.langfuse


def get_pool(request: Request) -> asyncpg.Pool:
    """FastAPI dependency: shared asyncpg connection pool."""
    if request.app.state.pool is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return request.app.state.pool


def get_economics_client(request: Request) -> httpx.AsyncClient:
    """FastAPI dependency: shared httpx client for Economics Service."""
    return request.app.state.economics_client
