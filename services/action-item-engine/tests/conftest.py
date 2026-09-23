"""Shared test fixtures for the Action-Item Engine tests.

All external dependencies (Langfuse, asyncpg pool, Economics Service) are
mocked so unit tests never require live credentials or a running Postgres.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import httpx
import pytest
from fastapi.testclient import TestClient

from main import app, get_economics_client, get_langfuse, get_pool


@pytest.fixture(autouse=True)
def _static_model_registry(monkeypatch):
    """Force the model registry onto its static fallback for every test.

    Prevents unit tests from attempting a live gateway /model/info fetch and
    keeps tier/pricing expectations deterministic (identical to the
    pre-registry hardcoded tables). Cache is cleared around each test so no
    state leaks between tests that patch registry internals.
    """
    from rules import _model_registry

    monkeypatch.setenv("AEP_MODEL_REGISTRY_ENABLED", "false")
    _model_registry.invalidate_cache()
    yield
    _model_registry.invalidate_cache()


@pytest.fixture
def mock_langfuse():
    """Fully-mocked AsyncLangfuseAPI with sub-clients."""
    from unittest.mock import MagicMock
    client = AsyncMock()
    client.trace = MagicMock()
    # trace.list returns an empty result by default (no scoped traces → OPT-02 skips scores check)
    empty_trace_result = MagicMock()
    empty_trace_result.data = []
    client.trace.list = AsyncMock(return_value=empty_trace_result)
    client.scores = AsyncMock()
    client.scores.get_many = AsyncMock()
    client.metrics = AsyncMock()
    client.metrics.metrics = AsyncMock()
    # observations mock for OPT-02 (Phase 6): returns empty data by default
    client.observations = MagicMock()
    empty_obs_result = MagicMock()
    empty_obs_result.data = []
    client.observations.get_many = AsyncMock(return_value=empty_obs_result)
    return client


@pytest.fixture
def mock_pool():
    """Mocked asyncpg Pool with connection context manager support."""
    pool = AsyncMock(spec=asyncpg.Pool)
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(return_value=None)   # default: no dedup match
    conn.fetch = AsyncMock(return_value=[])
    conn.execute = AsyncMock(return_value="UPDATE 1")
    # pool.acquire() must be an async context manager
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)
    return pool


@pytest.fixture
def mock_economics_client():
    """Mocked httpx.AsyncClient for Economics Service calls."""
    return AsyncMock(spec=httpx.AsyncClient)


@pytest.fixture
def test_client(mock_langfuse, mock_pool, mock_economics_client, monkeypatch):
    """FastAPI TestClient with all external dependencies overridden.

    Stubs env vars before TestClient starts so the lifespan constructor
    does not KeyError in CI environments.

    DATABASE_URL is stubbed — the lifespan asyncpg.create_pool() call is
    bypassed by patching asyncpg.create_pool to return the mock pool,
    avoiding any real DB connection attempt during unit tests.
    """
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_HOST", "https://cloud.langfuse.com")
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:test@localhost/aep_test")
    monkeypatch.setenv("ECONOMICS_SERVICE_URL", "http://localhost:8001")
    monkeypatch.setenv("AEP_CONTROL_PLANE_KEY", "aep-test-cp-key")
    monkeypatch.setenv("CONTROL_PLANE_URL", "http://localhost:8003")
    # OPT-02 (Phase 6): set MIN_SAMPLE_SIZE=0 so existing tests that don't
    # configure production scores are not blocked by the OPT-02 eval gate.
    monkeypatch.setenv("MIN_SAMPLE_SIZE", "0")
    app.dependency_overrides[get_langfuse] = lambda: mock_langfuse
    app.dependency_overrides[get_pool] = lambda: mock_pool
    app.dependency_overrides[get_economics_client] = lambda: mock_economics_client
    # Patch asyncpg.create_pool so lifespan does not attempt a real DB connection
    _lock_conn = AsyncMock()
    _lock_conn.fetchval = AsyncMock(return_value=True)
    with patch("main.asyncpg.create_pool", new=AsyncMock(return_value=mock_pool)), \
         patch("scheduler.asyncpg.connect", new=AsyncMock(return_value=_lock_conn)):
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client
    app.dependency_overrides.clear()
