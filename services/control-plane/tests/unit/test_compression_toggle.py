"""POST /compression/toggle — per-(project, feature) compression enrolment.

Replaces the previous suite, which asserted this endpoint pushed
``aep_compress_enabled`` + ``aep_eval_cleared`` in ``litellm_params`` to an untargeted
LiteLLM ``/model/update``. That design is gone (functional-gaps finding 15):

  * The request already carried project_id + feature and the handler ignored both.
  * The gateway's live compression switch is the per-feature dict populated from
    ``feature_compression_settings`` — which the endpoint never wrote — so the toggle
    never enrolled the feature it named.
  * ``aep_eval_cleared`` was set to ``body.enabled``, i.e. the endpoint self-certified
    the quality gate. It no longer makes a claim it cannot support; the gate lives on
    AIE ``POST /action-items/{id}/apply``.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest


PROJECT_ID = str(uuid.UUID("00000000-0000-0000-0000-0000000000bb"))


def _key_row(key: str = "retail-banking"):
    result = MagicMock()
    result.scalar_one_or_none = MagicMock(return_value=key)
    return result


def test_compression_toggle_persists_and_pushes_scoped(test_client, mock_session, mock_litellm_client):
    mock_session.execute = AsyncMock(return_value=_key_row())

    resp = test_client.post(
        "/compression/toggle",
        json={"project_id": PROJECT_ID, "feature": "summarize", "enabled": True},
    )
    assert resp.status_code == 200
    assert resp.json() == {"status": "applied", "enabled": True, "feature": "summarize"}

    mock_session.commit.assert_awaited()
    args, kwargs = mock_litellm_client.post.await_args
    assert args[0] == "/internal/compression/update"
    assert kwargs["json"] == {
        "project": "retail-banking",
        "feature": "summarize",
        "enabled": True,
    }


def test_compression_toggle_no_longer_claims_eval_cleared(test_client, mock_session, mock_litellm_client):
    """The endpoint must not emit an eval-gate flag it did not verify."""
    mock_session.execute = AsyncMock(return_value=_key_row())

    resp = test_client.post(
        "/compression/toggle",
        json={"project_id": PROJECT_ID, "feature": "summarize", "enabled": True},
    )
    assert resp.status_code == 200
    pushed = mock_litellm_client.post.await_args.kwargs["json"]
    assert "aep_eval_cleared" not in pushed
    assert "litellm_params" not in pushed


def test_compression_toggle_disable_pushes_false(test_client, mock_session, mock_litellm_client):
    mock_session.execute = AsyncMock(return_value=_key_row())

    resp = test_client.post(
        "/compression/toggle",
        json={"project_id": PROJECT_ID, "feature": "summarize", "enabled": False},
    )
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False
    assert mock_litellm_client.post.await_args.kwargs["json"]["enabled"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"feature": "summarize", "enabled": True},
        {"project_id": PROJECT_ID, "enabled": True},
        {"project_id": PROJECT_ID, "feature": "", "enabled": True},
        {"project_id": PROJECT_ID, "feature": "  ", "enabled": True},
    ],
)
def test_compression_toggle_rejects_unscoped_requests(test_client, payload):
    resp = test_client.post("/compression/toggle", json=payload)
    assert resp.status_code == 422


def test_compression_toggle_returns_500_when_postgres_fails(test_client, mock_session, mock_litellm_client):
    mock_session.execute = AsyncMock(return_value=_key_row())
    mock_session.commit = AsyncMock(side_effect=RuntimeError("pg down"))

    resp = test_client.post(
        "/compression/toggle",
        json={"project_id": PROJECT_ID, "feature": "summarize", "enabled": True},
    )
    assert resp.status_code == 500
    mock_session.rollback.assert_awaited()
    mock_litellm_client.post.assert_not_awaited()


def test_compression_toggle_survives_gateway_push_failure(test_client, mock_session, mock_litellm_client):
    """Non-fatal by design: the gateway reloads feature_* settings on restart."""
    mock_session.execute = AsyncMock(return_value=_key_row())
    mock_litellm_client.post = AsyncMock(side_effect=RuntimeError("gateway unreachable"))

    resp = test_client.post(
        "/compression/toggle",
        json={"project_id": PROJECT_ID, "feature": "summarize", "enabled": True},
    )
    assert resp.status_code == 200
    mock_session.commit.assert_awaited()
