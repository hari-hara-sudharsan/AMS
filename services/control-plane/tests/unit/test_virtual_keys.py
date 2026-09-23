"""GW-02-api: Virtual key creation unit tests."""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest


def _make_litellm_key_response():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "key": "sk-generated-virtual-key-abc123",
        "max_budget": 50.0,
        "expires": None,
    }
    mock_response.raise_for_status = MagicMock()
    return mock_response


def test_create_virtual_key_calls_litellm(test_client, mock_litellm_client, mock_session, monkeypatch):
    """POST /projects/{id}/virtual-keys calls LiteLLM /key/generate (GW-02-api, D-14)."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_key_response())

    resp = test_client.post(
        f"/projects/{project_id}/virtual-keys",
        json={"max_budget": 50.0, "budget_duration": "1d", "tags": ["ae.team:checkout"]},
    )
    assert resp.status_code == 201
    mock_litellm_client.post.assert_called_once()
    assert "/key/generate" in str(mock_litellm_client.post.call_args)


def test_create_virtual_key_response_shape(test_client, mock_litellm_client, mock_session, monkeypatch):
    """Response includes virtual_key from LiteLLM response (GW-02-api)."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_key_response())

    resp = test_client.post(
        f"/projects/{project_id}/virtual-keys",
        json={"max_budget": 50.0, "budget_duration": "1d", "tags": ["ae.team:checkout"]},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["virtual_key"] == "sk-generated-virtual-key-abc123"
    assert body["max_budget"] == 50.0
    assert body["budget_duration"] == "1d"
