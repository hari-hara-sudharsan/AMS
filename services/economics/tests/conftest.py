"""Shared test fixtures for Economics Service tests.

AsyncLangfuseAPI is mocked via unittest.mock.AsyncMock so unit tests
never require live Langfuse Cloud credentials.

Postgres cache is patched to (None, None) / no-op in all unit tests so
the cache layer degrades gracefully without a live DB.
"""
from __future__ import annotations

import sys
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app, get_langfuse


def _cache_seam_modules() -> list[str]:
    """Every already-imported module holding its own `get_cached` binding.

    `from cache import get_cached` binds a local name at import time, so patching
    `cache.get_cached` alone does not reach consumers. Before ADR-0010 Phase 2 the
    only consumer was `routers.metrics`; the endpoints now live in several
    `domains/*` modules, and `domains/cost` and `domains/usage` call the cache
    directly rather than only through `cached_metric`.

    Discovering the modules instead of listing them means a new domain that uses
    the cache cannot silently escape the mock and start hitting a real DB.
    """
    import routers.metrics  # noqa: F401  -- ensures every domain module is imported

    return [
        name
        for name, mod in list(sys.modules.items())
        if mod is not None
        and (name == "routers.metrics" or name.startswith("domains"))
        and hasattr(mod, "get_cached")
    ]


@pytest.fixture(autouse=True)
def patch_postgres_cache():
    """Patch get_cached and upsert_cache to be no-ops in unit tests.

    This ensures:
    - get_cached always returns (None, None) → endpoints always compute live
    - upsert_cache is a no-op → no DB required
    - Tests remain deterministic regardless of Postgres availability
    """
    with ExitStack() as stack:
        stack.enter_context(patch("cache.get_cached", new=AsyncMock(return_value=(None, None))))
        stack.enter_context(patch("cache.upsert_cache", new=AsyncMock()))
        for mod in _cache_seam_modules():
            stack.enter_context(
                patch(f"{mod}.get_cached", new=AsyncMock(return_value=(None, None)))
            )
            if hasattr(sys.modules[mod], "upsert_cache"):
                stack.enter_context(patch(f"{mod}.upsert_cache", new=AsyncMock()))
        yield


@pytest.fixture
def mock_langfuse():
    """Return a fully-mocked AsyncLangfuseAPI with sub-clients."""
    client = AsyncMock()
    client.trace = AsyncMock()
    client.trace.list = AsyncMock()
    client.scores = AsyncMock()
    client.scores.get_many = AsyncMock()
    client.metrics = AsyncMock()
    client.metrics.metrics = AsyncMock()
    meta = MagicMock()
    meta.total_pages = 1
    client.trace.list.return_value = MagicMock(data=[], meta=meta)
    client.scores.get_many.return_value = MagicMock(data=[], meta=meta)
    return client


@pytest.fixture(autouse=True)
def clear_fetcher_cache():
    """Keep unit tests isolated from fetchers.py module-level request cache."""
    import fetchers

    fetchers._cache.clear()
    fetchers._inflight.clear()
    yield
    fetchers._cache.clear()
    fetchers._inflight.clear()


@pytest.fixture(autouse=True)
def neutralize_ingest_cutoff():
    """Prime the ingestion-cutoff cache to 'no floor' for unit tests.

    The read-model query paths now floor their window start to the ingestion
    checkpoint via ``ingest_checkpoint.floor_dt`` -> ``get_ingest_cutoff``. With a
    warm 'no cutoff' cache, ``floor_dt`` is a no-op and issues NO extra checkpoint
    query, so the ordered-result fake sessions used by the read-model behavior
    tests stay aligned. Tests that specifically exercise the checkpoint reset or
    monkeypatch this themselves (their own fixtures run after this one).
    """
    import time

    import ingest_checkpoint

    ingest_checkpoint._cache = (time.monotonic() + 3600.0, None)
    yield
    ingest_checkpoint._cache = None


@pytest.fixture
def test_client(mock_langfuse, monkeypatch):
    """FastAPI TestClient with mock Langfuse injected via dependency override.

    Stubs LANGFUSE_* and DATABASE_URL env vars before TestClient starts so
    the lifespan does not KeyError or attempt a real DB connection.
    """
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_HOST", "https://cloud.langfuse.com")
    # Leave DATABASE_URL unset so economics boots in cache-disabled passthrough mode.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app.dependency_overrides[get_langfuse] = lambda: mock_langfuse
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
