"""Shared test fixtures for the Control Plane tests.

All external dependencies (SQLAlchemy session, LiteLLM httpx client) are mocked
so unit tests never require live credentials, a running Postgres, or a running LiteLLM.
"""
from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from main import app, get_litellm_client, get_session


@pytest.fixture
def mock_session():
    """Fully-mocked AsyncSession with async context manager support."""
    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.add = MagicMock()
    session.refresh = AsyncMock()
    # async context manager support for session.begin()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=None)
    return session


@pytest.fixture
def mock_litellm_client():
    """Mocked httpx.AsyncClient for LiteLLM admin API calls."""
    client = AsyncMock(spec=httpx.AsyncClient)
    # Default: successful 200 response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"status": "success"}
    mock_response.raise_for_status = MagicMock()
    client.post = AsyncMock(return_value=mock_response)
    client.get = AsyncMock(return_value=mock_response)
    return client


@pytest.fixture
def test_client(mock_session, mock_litellm_client, monkeypatch):
    """FastAPI TestClient with all external dependencies overridden.

    Stubs env vars before TestClient starts so the lifespan constructor
    does not KeyError in CI environments.
    The lifespan engine construction is bypassed by overriding get_session
    dependency directly — no real DB connection is attempted.
    """
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/aep_test")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-test-master")
    monkeypatch.setenv("LITELLM_URL", "http://localhost:4000")
    app.dependency_overrides[get_session] = lambda: mock_session
    app.dependency_overrides[get_litellm_client] = lambda: mock_litellm_client
    from unittest.mock import patch, AsyncMock as AM
    mock_engine = MagicMock(dispose=AM())
    with patch("database.create_engine", return_value=(mock_engine, MagicMock())):
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client
    app.dependency_overrides.clear()
