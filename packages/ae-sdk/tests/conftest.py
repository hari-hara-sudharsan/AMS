"""Shared fixtures for AEP SDK tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


_REPO_ROOT = Path(__file__).resolve().parents[3]
_SERVICES_DIR = _REPO_ROOT / "services"
_GATEWAY_DIR = _SERVICES_DIR / "gateway"

for path in (_SERVICES_DIR, _GATEWAY_DIR):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

os.environ.setdefault("USER_COMPRESS_TOKEN_THRESHOLD", "100")


@pytest.fixture
def mock_langfuse_client():
    """Mock Langfuse v4 get_client() return value."""
    client = MagicMock()
    client.create_score = MagicMock(return_value=None)
    client.flush = MagicMock(return_value=None)
    client.api = MagicMock()
    client.api.traces = MagicMock()
    client.api.traces.get = MagicMock(return_value=None)
    return client


@pytest.fixture
def mock_litellm_proxy_url():
    """Standard mock LiteLLM proxy base URL for tests."""
    return "http://localhost:4000"


@pytest.fixture
def sample_aep_config():
    """A complete AEPConfig for use in tests."""
    from ae._config import AEPConfig, GuardrailConfig
    return AEPConfig(
        project="test-project",
        env="test",
        api_key="sk-aep-test-key",
        gateway_url="http://localhost:4000",
        langfuse_public_key="pk-lf-test",
        langfuse_secret_key="sk-lf-test",
        langfuse_host="https://cloud.langfuse.com",
        default_tags={"team": "test-team"},
        guardrail=GuardrailConfig(
            max_iterations=10,
            max_cost_usd=1.0,
            on_breach="abort",
        ),
    )
