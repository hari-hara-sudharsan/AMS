"""CP-03: Action item apply/revert atomicity unit tests.

Tests LiteLLM push + status update succeed/fail together using dependency overrides.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest


def _make_litellm_success():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"status": "success"}
    mock_response.raise_for_status = MagicMock()
    return mock_response


def _mock_open_action_item(item_id: uuid.UUID, project_id: uuid.UUID):
    """Create a mock ActionItem ORM object in 'open' status."""
    item = MagicMock()
    item.id = item_id
    item.project_id = project_id
    item.status = "open"
    item.quality_risk = "none"
    item.payload = {"_litellm_endpoint": "/model/update", "model_name": "tier-mid"}
    item.resolved_at = None
    return item


def _mock_applied_action_item(item_id: uuid.UUID, project_id: uuid.UUID):
    """Create a mock ActionItem ORM object in 'applied' status."""
    item = MagicMock()
    item.id = item_id
    item.project_id = project_id
    item.status = "applied"
    item.quality_risk = "none"
    item.payload = {"_litellm_endpoint": "/model/update", "model_name": "tier-mid"}
    item.resolved_at = None
    return item


def test_apply_atomicity(test_client, mock_litellm_client, mock_session, monkeypatch):
    """Apply action item: LiteLLM push succeeds + status becomes 'applied' (CP-03)."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    item_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())
    mock_item = _mock_open_action_item(item_id, project_id)
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_item
    mock_session.execute = AsyncMock(return_value=mock_result)

    resp = test_client.post(f"/action-items/{item_id}/apply")
    assert resp.status_code == 200
    assert resp.json()["status"] == "applied"
    mock_litellm_client.post.assert_called_once()
    mock_session.commit.assert_awaited()


def test_litellm_failure_records_applied_with_warning(test_client, mock_litellm_client, mock_session, monkeypatch):
    """LiteLLM push fails: graceful degradation â€” item recorded as applied with a
    warning (managed/declarative gateway may reject hot config pushes), returns 200."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    item_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_error_response = MagicMock()
    mock_error_response.status_code = 500
    mock_error_response.text = "internal error"
    mock_litellm_client.post = AsyncMock(
        side_effect=httpx.HTTPStatusError("500", request=MagicMock(), response=mock_error_response)
    )
    mock_item = _mock_open_action_item(item_id, project_id)
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_item
    mock_session.execute = AsyncMock(return_value=mock_result)

    resp = test_client.post(f"/action-items/{item_id}/apply")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "applied"
    assert body["warn"] is not None
    assert resp.headers.get("X-AEP-Warn") is not None
    mock_session.commit.assert_awaited()


def test_postgres_sync_fail_warn_header(test_client, mock_litellm_client, mock_session, monkeypatch):
    """LiteLLM succeeds, Postgres update fails: HTTP 200 + X-AEP-Warn header (CP-03, D-02)."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    item_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())
    mock_session.commit = AsyncMock(side_effect=Exception("db gone"))
    mock_item = _mock_open_action_item(item_id, project_id)
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_item
    mock_session.execute = AsyncMock(return_value=mock_result)

    resp = test_client.post(f"/action-items/{item_id}/apply")
    assert resp.status_code == 200
    warn_header = resp.headers.get("X-AEP-Warn") or resp.headers.get("x-aep-warn")
    assert warn_header is not None
    assert "postgres-sync-failed" in warn_header


def test_smart_routing_apply_pushes_route_quality_sentinel(test_client, mock_litellm_client, mock_session, monkeypatch):
    """smart_routing apply reuses the model-override channel with the route:quality
    sentinel — feature_model_overrides upsert + gateway /internal/model-override/update."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    item_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    item = MagicMock()
    item.id = item_id
    item.project_id = project_id
    item.status = "open"
    item.kind = "smart_routing"
    item.quality_risk = "eval_required"
    item.scope = {"feature": "assist"}
    item.payload = {"candidate_model": "route:quality", "current_tier": "tier-high"}
    item.resolved_at = None

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = item
    mock_session.execute = AsyncMock(return_value=mock_result)

    resp = test_client.post(f"/action-items/{item_id}/apply")
    assert resp.status_code == 200
    assert resp.json()["status"] == "applied"

    # Gateway push carries the sentinel, not a pinned model.
    push_calls = [c for c in mock_litellm_client.post.call_args_list if c.args and c.args[0] == "/internal/model-override/update"]
    assert len(push_calls) == 1
    body = push_calls[0].kwargs["json"]
    assert body["override_model"] == "route:quality"
    assert body["feature"] == "assist"
    mock_session.commit.assert_awaited()


def test_apply_pushes_project_key_not_uuid(test_client, mock_litellm_client, mock_session, monkeypatch):
    """Gateway pushes must carry the project *key* (ae.project tag value), not the
    UUID — UUID-keyed entries are silently inert in the gateway hook lookups."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    item_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    item = MagicMock()
    item.id = item_id
    item.project_id = project_id
    item.status = "open"
    item.kind = "model_downgrade"
    item.quality_risk = "eval_required"
    item.scope = {"feature": "fraud-triage"}
    item.payload = {"candidate_model": "gpt-5.6-luna"}
    item.resolved_at = None

    def _execute_side_effect(stmt, params=None):
        result = MagicMock()
        if "FROM projects" in str(stmt):
            result.scalar_one_or_none.return_value = "retail-banking"
        else:
            result.scalar_one_or_none.return_value = item
        return result

    mock_session.execute = AsyncMock(side_effect=_execute_side_effect)

    resp = test_client.post(f"/action-items/{item_id}/apply")
    assert resp.status_code == 200
    assert resp.json()["status"] == "applied"

    push_calls = [c for c in mock_litellm_client.post.call_args_list if c.args and c.args[0] == "/internal/model-override/update"]
    assert len(push_calls) == 1
    body = push_calls[0].kwargs["json"]
    assert body["project"] == "retail-banking", f"expected project key, got {body['project']!r}"
    assert body["override_model"] == "gpt-5.6-luna"


def test_prompt_compress_apply_forwards_eval_compressed_prompt(test_client, mock_litellm_client, mock_session, monkeypatch):
    """The eval-time compressed system prompt (payload.compressed_system_preview)
    must be forwarded in the gateway push so the gateway pre-warms its
    compression cache — the evaluated artifact is used, not discarded."""
    project_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    item_id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    mock_litellm_client.post = AsyncMock(return_value=_make_litellm_success())

    item = MagicMock()
    item.id = item_id
    item.project_id = project_id
    item.status = "open"
    item.kind = "prompt_compress"
    item.quality_risk = "eval_required"
    item.scope = {"feature": "loan-application"}
    item.payload = {
        "prompt_hash": "abc123",
        "compressed_system_preview": {
            "original_text": "FULL UNDERWRITING MANUAL " * 100,
            "compressed_text": "UNDERWRITING MANUAL " * 50,
            "compressed_tokens": 1200,
            "ratio_achieved": 0.62,
        },
    }
    item.resolved_at = None

    def _execute_side_effect(stmt, params=None):
        result = MagicMock()
        if "FROM projects" in str(stmt):
            result.scalar_one_or_none.return_value = "retail-banking"
        else:
            result.scalar_one_or_none.return_value = item
        return result

    mock_session.execute = AsyncMock(side_effect=_execute_side_effect)

    resp = test_client.post(f"/action-items/{item_id}/apply")
    assert resp.status_code == 200
    assert resp.json()["status"] == "applied"

    push_calls = [c for c in mock_litellm_client.post.call_args_list if c.args and c.args[0] == "/internal/compression/update"]
    assert len(push_calls) == 1
    body = push_calls[0].kwargs["json"]
    assert body["project"] == "retail-banking"
    assert body["feature"] == "loan-application"
    assert body["enabled"] is True
    assert body["compressed_text"].startswith("UNDERWRITING MANUAL")
    assert body["original_text"].startswith("FULL UNDERWRITING MANUAL")
    assert body["compressed_tokens"] == 1200
    assert abs(body["ratio"] - 0.62) < 1e-9
