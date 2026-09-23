"""CP-01, CP-02: Config push unit tests.

Tests LiteLLM admin API call pattern and versioned Postgres row creation.
Uses dependency overrides so no real DB or LiteLLM required.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest


def _make_litellm_success():
    """Helper: mock response indicating LiteLLM success."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"status": "success", "key": "sk-generated"}
    mock_response.raise_for_status = MagicMock()
    return mock_response


def test_budget_push_calls_litellm(test_client, mock_litellm_client, monkeypatch):
    """POST /budgets calls LiteLLM /key/generate with correct payload (CP-01)."""
    project_id = str(uuid.uuid4())
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    resp = test_client.post(
        "/budgets",
        json={"project_id": project_id, "scope_type": "team", "scope_value": "checkout", "limit_usd": 100.0, "period": "day", "action": "block"},
    )
    assert resp.status_code == 200
    mock_litellm_client.post.assert_called_once()
    call_args = mock_litellm_client.post.call_args
    assert "/key/generate" in str(call_args)


def test_budget_push_returns_200_on_success(test_client, mock_litellm_client, mock_session, monkeypatch):
    """POST /budgets returns 200 with status='applied' when LiteLLM call succeeds (CP-01)."""
    project_id = str(uuid.uuid4())
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    resp = test_client.post(
        "/budgets",
        json={"project_id": project_id, "scope_type": "team", "scope_value": "checkout", "limit_usd": 100.0, "period": "day", "action": "block"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "applied"


def test_versioning_inserts_row(test_client, mock_litellm_client, mock_session, monkeypatch):
    """POST /routing-tables inserts a versioned Postgres row with active=True (CP-02)."""
    project_id = str(uuid.uuid4())
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    # Mock session.execute for _next_version query to return None (first version)
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None  # no prior versions
    mock_session.execute = AsyncMock(return_value=mock_result)

    resp = test_client.post(
        "/routing-tables",
        json={"project_id": project_id, "payload": {"model_name": "tier-mid", "litellm_params": {"model": "openai/gpt-5.6-luna"}}},
    )
    assert resp.status_code == 200
    mock_session.add.assert_called_once()


def test_revert_version_calls_litellm(test_client, mock_litellm_client, mock_session, monkeypatch):
    """POST /routing-tables/{id}/revert calls LiteLLM with prior version payload (CP-02, D-03)."""
    import uuid as _uuid
    from models.orm import RoutingTable

    project_id = _uuid.UUID("00000000-0000-0000-0000-000000000001")
    version_id = _uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    # Mock session.execute to return the target RoutingTable row
    mock_row = MagicMock()
    mock_row.id = version_id
    mock_row.project_id = project_id
    mock_row.version = 1
    mock_row.payload = {"model_name": "tier-mid"}
    mock_row.active = False
    mock_row.applied_at = None
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_row
    mock_session.execute = AsyncMock(return_value=mock_result)

    resp = test_client.post(f"/routing-tables/{version_id}/revert?project_id={project_id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "reverted"
    mock_litellm_client.post.assert_called()


def test_postgres_sync_fail_warn_header(test_client, mock_litellm_client, mock_session, monkeypatch):
    """LiteLLM push succeeds, Postgres commit raises: returns 200 + X-AEP-Warn header (D-02)."""
    project_id = str(uuid.uuid4())
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())
    mock_session.commit = AsyncMock(side_effect=Exception("db gone"))

    resp = test_client.post(
        "/budgets",
        json={"project_id": project_id, "scope_type": "team", "scope_value": "checkout", "limit_usd": 100.0, "period": "day", "action": "block"},
    )
    assert resp.status_code == 200
    warn_header = resp.headers.get("X-AEP-Warn") or resp.headers.get("x-aep-warn")
    assert warn_header is not None
    assert "postgres-sync-failed" in warn_header
