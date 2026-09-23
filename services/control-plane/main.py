"""AEP Control Plane — FastAPI entry point.

Sole authorized writer of LiteLLM gateway config.
Pushes versioned budgets, routing tables, and cache toggles to LiteLLM admin API.
Stores every push as a versioned row in Postgres via SQLAlchemy 2.x async ORM.

Port: 8003 (LiteLLM=4000, Economics=8001, AIE=8002).

IMPORTANT: Uses SQLAlchemy async_sessionmaker (not asyncpg.create_pool).
This service is the sole Postgres schema owner via Alembic migrations.
"""
from __future__ import annotations

import asyncio
import logging
import os
import ssl
import sys
from contextlib import asynccontextmanager

# asyncpg SSL handshake intermittently resets/deadlocks on the Windows
# ProactorEventLoop (ConnectionResetError WinError 10054 / OSError WinError 121),
# which makes every DB-backed endpoint 500 at runtime. The SelectorEventLoop does
# not have this problem. Mirrors the workaround in economics/main.py and the
# Alembic migrations env.py — must run before uvicorn creates the event loop.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

# Behind a TLS-inspecting proxy (e.g. Zscaler) Python's certifi bundle does not
# trust the corporate CA root, so HTTPS pushes to the LiteLLM gateway fail with
# CERTIFICATE_VERIFY_FAILED. truststore uses the OS trust store (which includes
# the Zscaler root). Falls back to httpx's default verification when unavailable.
try:
    import ssl as _ssl
    import truststore as _truststore
    _LITELLM_SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:  # pragma: no cover - truststore optional
    _LITELLM_SSL_VERIFY = True
from fastapi import FastAPI

import uuid

import database
from models.orm import Project
from routers.action_items import router as cp_action_items_router
from routers.agents import router as agents_router
from routers.budgets import router as budgets_router
from routers.cache import router as cache_router
from routers.compression import router as compression_router
from routers.discovery import router as discovery_router
from routers.playground import router as playground_router
from routers.projects import router as projects_router
from routers.routing_tables import router as routing_tables_router
from routers.virtual_keys import router as virtual_keys_router

logger = logging.getLogger(__name__)

from deps import get_litellm_client, get_session  # noqa: F401, E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLAlchemy async session factory + httpx LiteLLM client.

    Teardown: dispose engine, close httpx client.
    """
    # 0. Migrations are normally run by the VS Code/task command before API startup.
    # Keep startup migration opt-in so local service restarts do not create extra
    # Postgres pressure or hide migration failures behind a running API process.
    if os.environ.get("RUN_MIGRATIONS_ON_STARTUP", "false").lower() in {"1", "true", "yes"}:
        try:
            migrations_dir = os.path.join(os.path.dirname(__file__), "migrations")
            alembic_cfg = AlembicConfig(os.path.join(migrations_dir, "alembic.ini"))
            alembic_cfg.set_main_option("script_location", migrations_dir)
            await asyncio.to_thread(alembic_command.upgrade, alembic_cfg, "head")
            logger.info("Alembic migrations applied")
        except Exception as exc:
            logger.warning("Alembic migration failed (non-fatal): %s", exc)

    # 1. SQLAlchemy async engine + session factory (D-04, D-07)
    engine, session_maker = database.create_engine()
    app.state.async_session_maker = session_maker
    app.state.engine = engine
    logger.info("SQLAlchemy async engine created")

    # 1b. Seed the "default" project. It is the shared bucket for genuinely-
    # untagged spend AND internal AEP system-agent traffic (LLMLingua compressor,
    # eval-judge, discovery/batch/router classifiers, playground) — see ADR-0009.
    # Unlike tenant projects it is never registered via the SDK's ae.init(), so
    # without this it would never appear in GET /projects (and thus never show up
    # in the dashboard's project picker) even though economics does ingest its
    # spend. Idempotent: ON CONFLICT DO NOTHING leaves any later manual rename
    # in place.
    try:
        from sqlalchemy.dialects.postgresql import insert as _pg_insert

        async with session_maker() as _session:
            await _session.execute(
                _pg_insert(Project)
                .values(id=uuid.uuid4(), tenant_id=None, key="default", name="Default (Untagged & System)")
                .on_conflict_do_nothing(index_elements=["key"])
            )
            await _session.commit()
        logger.info("Seeded 'default' project")
    except Exception as exc:
        logger.warning("Failed to seed 'default' project (non-fatal): %s", exc)

    # 2. LiteLLM admin API httpx client (D-16)
    app.state.litellm_client = httpx.AsyncClient(
        base_url=os.environ.get("LITELLM_URL", "http://localhost:4000"),
        headers={"Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}"},
        verify=_LITELLM_SSL_VERIFY,
        timeout=30.0,
    )
    logger.info("LiteLLM httpx client initialized")

    yield

    # Teardown
    await app.state.engine.dispose()
    await app.state.litellm_client.aclose()
    logger.info("Control Plane lifespan shutdown complete")


app = FastAPI(
    title="AEP Control Plane",
    version="0.1.0",
    description="Sole authorized writer of LiteLLM gateway config; versioned config pushes with atomic apply/revert",
    lifespan=lifespan,
)


app.include_router(agents_router)
app.include_router(budgets_router)
app.include_router(projects_router)
app.include_router(routing_tables_router)
app.include_router(cache_router)
app.include_router(compression_router)
app.include_router(cp_action_items_router)
app.include_router(virtual_keys_router)
app.include_router(playground_router)
app.include_router(discovery_router)


@app.get("/health")
async def health() -> dict:
    """Health check — exempt from auth (D-13)."""
    return {"status": "ok"}
