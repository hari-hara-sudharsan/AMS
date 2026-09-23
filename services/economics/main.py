"""AEP Economics Service — FastAPI entry point.

Reads Langfuse Cloud API to compute four economics metrics:
  AN-01  cost-per-task
  AN-02  cost-per-outcome
  AN-03  tail-risk
  AN-04  unit-economics trend

Port: 8001 (avoids conflict with LiteLLM on 4000).

IMPORTANT: Uses AsyncLangfuseAPI(username=pk, password=sk) directly.
DO NOT call get_client() here — it requires ae.init() in same process.
"""
from __future__ import annotations

import asyncio
import logging
import os
import ssl
import sys
from contextlib import asynccontextmanager

# asyncpg SSL handshake intermittently deadlocks on the Windows ProactorEventLoop
# (OSError WinError 121 "semaphore timeout"). The SelectorEventLoop does not have
# this problem. Mirrors the workaround already used in the Alembic env.py.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import httpx
from fastapi import FastAPI, Request
from langfuse.api import AsyncLangfuseAPI

import database

try:
    import truststore
    _ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
except Exception:
    _ssl_ctx = True  # httpx default

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Build AsyncLangfuseAPI and Postgres engine on startup.

    Postgres engine initialization is guarded: if DATABASE_URL is absent
    the service boots in cache-disabled passthrough mode rather than crashing.
    """
    public_key = os.environ["LANGFUSE_PUBLIC_KEY"]
    app.state.langfuse = AsyncLangfuseAPI(
        base_url=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        username=public_key,
        password=os.environ["LANGFUSE_SECRET_KEY"],
        x_langfuse_public_key=public_key,
        httpx_client=httpx.AsyncClient(verify=_ssl_ctx, timeout=30.0),
    )
    logger.info("AsyncLangfuseAPI client initialized")

    # Initialize Postgres cache (no-op if DATABASE_URL is absent).
    database.create_engine()

    # Ensure the cache table exists (idempotent CREATE TABLE IF NOT EXISTS).
    from cache import ensure_cache_table
    await ensure_cache_table()

    # Open one connection up front and keep it warm so the first dashboard read
    # doesn't pay the ~2.2s cold TLS-handshake tax to a remote PostgreSQL.
    app.state.keepalive_task = None
    await database.warm_pool()
    app.state.keepalive_task = asyncio.create_task(database.keepalive_loop())

    # Start the 24h overview refresh loop (sync -> rollups -> snapshots) unless
    # disabled. Reads stay fast; this keeps snapshots current automatically.
    app.state.refresh_task = None
    if os.environ.get("OVERVIEW_REFRESH_ENABLED", "true").lower() in {"1", "true", "yes"}:
        from refresh import refresh_loop  # noqa: PLC0415
        app.state.refresh_task = asyncio.create_task(refresh_loop())
        logger.info(
            "overview refresh loop started (interval=%ss)",
            os.environ.get("REFRESH_INTERVAL_SECONDS", "86400"),
        )
    else:
        logger.info("overview refresh loop disabled (OVERVIEW_REFRESH_ENABLED=false)")

    # Start the 2h tail-risk/runaway-sessions cache refresh loop unless disabled.
    # Initial delay = interval (2h) so restarts never trigger an immediate Langfuse fetch.
    app.state.tail_risk_refresh_task = None
    if os.environ.get("TAIL_RISK_REFRESH_ENABLED", "true").lower() in {"1", "true", "yes"}:
        from tail_risk_refresh import tail_risk_refresh_loop  # noqa: PLC0415
        app.state.tail_risk_refresh_task = asyncio.create_task(
            tail_risk_refresh_loop(app.state.langfuse)
        )
        logger.info(
            "tail-risk refresh loop started (interval=%ss, fires after first sleep)",
            os.environ.get("TAIL_RISK_REFRESH_INTERVAL_SECONDS", "7200"),
        )
    else:
        logger.info("tail-risk refresh loop disabled (TAIL_RISK_REFRESH_ENABLED=false)")

    # Start the ROI-baseline worker loop unless disabled. Without this, agents
    # left at roi_status IN (NULL, 'pending', 'failed', 'insufficient_evidence')
    # by a failed/timed-out synchronous registration-time LLM call never get
    # retried, so the Agents page's ROI status column shows "pending" forever
    # for them until someone manually hits POST /api/metrics/agent-roi/refresh.
    app.state.roi_worker_task = None
    if os.environ.get("ROI_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
        from roi_worker import roi_worker_loop  # noqa: PLC0415
        app.state.roi_worker_task = asyncio.create_task(roi_worker_loop())
        logger.info(
            "ROI worker loop started (interval=%ss, batch_size=%s)",
            os.environ.get("ROI_WORKER_INTERVAL_SECONDS", "30"),
            os.environ.get("ROI_WORKER_BATCH_SIZE", "5"),
        )
    else:
        logger.info("ROI worker loop disabled (ROI_WORKER_ENABLED=false)")

    yield

    # Shutdown: stop the refresh loop, then dispose the Postgres engine.
    if app.state.refresh_task is not None:
        app.state.refresh_task.cancel()
        try:
            await app.state.refresh_task
        except asyncio.CancelledError:
            pass
    if app.state.tail_risk_refresh_task is not None:
        app.state.tail_risk_refresh_task.cancel()
        try:
            await app.state.tail_risk_refresh_task
        except asyncio.CancelledError:
            pass
    if app.state.keepalive_task is not None:
        app.state.keepalive_task.cancel()
        try:
            await app.state.keepalive_task
        except asyncio.CancelledError:
            pass
    if app.state.roi_worker_task is not None:
        app.state.roi_worker_task.cancel()
        try:
            await app.state.roi_worker_task
        except asyncio.CancelledError:
            pass
    await database.dispose_engine()


app = FastAPI(
    title="AEP Economics Service",
    version="0.1.0",
    description="Compute cost-per-task, cost-per-outcome, tail-risk, and trend from Langfuse",
    lifespan=lifespan,
)


def get_langfuse(request: Request) -> AsyncLangfuseAPI:
    """FastAPI dependency: return the shared AsyncLangfuseAPI client."""
    return request.app.state.langfuse


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


# Import and register the metrics router
from routers.metrics import router as metrics_router  # noqa: E402

app.include_router(metrics_router)
