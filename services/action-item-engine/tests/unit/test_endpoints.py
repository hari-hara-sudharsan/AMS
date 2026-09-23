"""Endpoint contract tests for the Action-Item Engine REST API.

All tests use the test_client fixture from conftest.py which mocks all
external dependencies (Langfuse, asyncpg pool, Economics Service).
Phase 4: apply endpoint delegates to Control Plane — CP call is patched via
unittest.mock.patch on httpx.AsyncClient.
"""
from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# Shared item UUIDs used across tests
ITEM_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
PROJECT_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")


def _make_item_row(quality_risk: str = "eval_required", status: str = "open") -> dict:
    """Return a sample action item row as returned by asyncpg fetchrow."""
    return {
        "id": ITEM_ID,
        "project_id": PROJECT_ID,
        "kind": "model_downgrade",
        "scope": '{"feature": "cart"}',
        "scope_hash": "abc123",
        "est_savings_usd_yr": 100.0,
        "quality_risk": quality_risk,
        "status": status,
        "payload": '{"routing_update": {}}',
        "created_at": None,
        "resolved_at": None,
    }


def test_list_action_items_returns_200(test_client, mock_pool):
    """AI-02: GET /action-items returns 200 with empty items list."""
    # Configure fetch to return empty list (default from conftest)
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetch.return_value = []

    response = test_client.get(
        "/action-items",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 200
    body = response.json()
    assert "items" in body
    assert body["items"] == []
    assert body["total"] == 0


def test_apply_blocked_no_eval(test_client, mock_pool, mock_langfuse):
    """AI-03: POST /action-items/{id}/apply with quality_risk='eval_required' returns 422 when no eval score."""
    # DB returns an item requiring eval gate
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(quality_risk="eval_required", status="open")

    # Langfuse returns no passing score
    scores_result = MagicMock()
    scores_result.data = []
    mock_langfuse.scores.get_many = AsyncMock(return_value=scores_result)

    response = test_client.post(
        f"/action-items/{ITEM_ID}/apply",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 422
    detail = response.json().get("detail", {})
    assert detail.get("eval_status") == "pending"
    assert detail.get("required_score") == f"aep-eval-{ITEM_ID}"
    assert detail.get("threshold") == pytest.approx(0.7)


def _make_cp_apply_success():
    """Mock httpx response for a successful CP /action-items/{id}/apply call."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": str(ITEM_ID), "status": "applied"}
    mock_resp.text = '{"id": "' + str(ITEM_ID) + '", "status": "applied"}'
    return mock_resp


def test_apply_allowed_eval_passes(test_client, mock_pool, mock_langfuse):
    """AI-03: POST /action-items/{id}/apply with quality_risk='eval_required' returns 200 when eval score passes.
    Phase 4: delegates to Control Plane after eval gate passes (CP-03).
    """
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(quality_risk="eval_required", status="open")
    conn.execute.return_value = "UPDATE 1"

    # Langfuse returns a passing score
    score_obj = MagicMock()
    score_obj.value = 0.9
    scores_result = MagicMock()
    scores_result.data = [score_obj]
    mock_langfuse.scores.get_many = AsyncMock(return_value=scores_result)

    # Mock the CP delegation httpx call
    mock_cp_client = AsyncMock()
    mock_cp_client.__aenter__ = AsyncMock(return_value=mock_cp_client)
    mock_cp_client.__aexit__ = AsyncMock(return_value=None)
    mock_cp_client.post = AsyncMock(return_value=_make_cp_apply_success())

    with patch("domains.lifecycle.router.httpx.AsyncClient", return_value=mock_cp_client):
        response = test_client.post(
            f"/action-items/{ITEM_ID}/apply",
            params={"project_id": str(PROJECT_ID)},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "applied"
    assert str(body["id"]) == str(ITEM_ID)


def test_apply_allowed_no_risk(test_client, mock_pool, mock_langfuse):
    """AI-03: POST /action-items/{id}/apply with quality_risk='none' skips eval gate and returns 200.
    Phase 4: delegates to Control Plane after eval gate check (CP-03).
    """
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(quality_risk="none", status="open")
    conn.execute.return_value = "UPDATE 1"

    # Mock the CP delegation httpx call
    mock_cp_client = AsyncMock()
    mock_cp_client.__aenter__ = AsyncMock(return_value=mock_cp_client)
    mock_cp_client.__aexit__ = AsyncMock(return_value=None)
    mock_cp_client.post = AsyncMock(return_value=_make_cp_apply_success())

    with patch("domains.lifecycle.router.httpx.AsyncClient", return_value=mock_cp_client):
        response = test_client.post(
            f"/action-items/{ITEM_ID}/apply",
            params={"project_id": str(PROJECT_ID)},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "applied"
    # Eval gate must NOT have been called when quality_risk is 'none'
    mock_langfuse.scores.get_many.assert_not_called()


def test_dismiss_action_item(test_client, mock_pool):
    """AI-02: POST /action-items/{id}/dismiss sets status='dismissed'."""
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(quality_risk="none", status="open")
    conn.execute.return_value = "UPDATE 1"

    response = test_client.post(
        f"/action-items/{ITEM_ID}/dismiss",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "dismissed"


def test_revert_action_item(test_client, mock_pool):
    """AI-02: POST /action-items/{id}/revert delegates to CP, which resets the
    live status to 'open' so the item can be re-applied (the 'reverted' outcome
    is recorded in history). Mirrors the apply CP-delegation pattern."""
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    # First fetch: item is 'applied' (status check passes). After CP reverts the
    # gateway config it resets the row to 'open'; the endpoint reloads and
    # returns that.
    conn.fetchrow.side_effect = [
        _make_item_row(quality_risk="none", status="applied"),
        _make_item_row(quality_risk="none", status="open"),
    ]
    conn.execute.return_value = "UPDATE 1"

    # Mock the CP delegation httpx call (revert mirrors apply).
    mock_cp_revert = MagicMock()
    mock_cp_revert.status_code = 200
    mock_cp_revert.text = '{"id": "' + str(ITEM_ID) + '", "status": "reverted"}'
    mock_cp_client = AsyncMock()
    mock_cp_client.__aenter__ = AsyncMock(return_value=mock_cp_client)
    mock_cp_client.__aexit__ = AsyncMock(return_value=None)
    mock_cp_client.post = AsyncMock(return_value=mock_cp_revert)

    with patch("domains.lifecycle.router.httpx.AsyncClient", return_value=mock_cp_client):
        response = test_client.post(
            f"/action-items/{ITEM_ID}/revert",
            params={"project_id": str(PROJECT_ID)},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "open"


# ---------------------------------------------------------------------------
# Phase 6 OPT-02: model_downgrade apply endpoint tests
# ---------------------------------------------------------------------------


class TestModelDowngradeApply:
    """Unit tests for OPT-02 eval-gated model_downgrade apply (Phase 6).

    These tests verify:
    1. trace.list is called with project+feature tags (multi-tenancy scoping)
    2. candidate_obs is filtered to scoped_trace_ids (not all-tenant)
    3. 422 returned when sample_size < MIN_SAMPLE_SIZE
    4. Delegates to CP when sample passes
    """

    def _make_db_row(self, kind="model_downgrade", quality_risk="eval_required", status="open", candidate_model="gpt-5.6-luna"):
        return {
            "id": uuid.uuid4(),
            "project_id": uuid.uuid4(),
            "kind": kind,
            "scope": {"feature": "search"},
            "est_savings_usd_yr": 1200.0,
            "quality_risk": quality_risk,
            "status": status,
            "payload": json.dumps({"candidate_model": candidate_model, "routing_update": {"from": "tier-high", "to": "tier-mid"}}),
            "created_at": None,
            "resolved_at": None,
        }

    async def test_model_downgrade_apply_returns_422_when_sample_size_insufficient(self, monkeypatch):
        """OPT-02: 422 with eval_status=insufficient when fewer than MIN_SAMPLE_SIZE scores.

        Also verifies trace.list is called with project+feature tags (multi-tenancy).
        """
        from domains.lifecycle.router import apply_action_item

        row = self._make_db_row()
        pool = AsyncMock()

        async def mock_get_item(pool, item_id, project_id):
            return row

        langfuse = MagicMock()

        # AI-03 gate passes (score exists)
        eval_gate_result = MagicMock()
        eval_gate_result.data = [MagicMock(value=0.9)]
        langfuse.scores.get_many = AsyncMock(return_value=eval_gate_result)

        # OPT-02 Step 1: trace.list returns 2 scoped traces
        trace_result = MagicMock()
        scoped_trace_ids = [str(uuid.uuid4()), str(uuid.uuid4())]
        trace_result.data = [MagicMock(id=tid) for tid in scoped_trace_ids]
        langfuse.trace = MagicMock()
        langfuse.trace.list = AsyncMock(return_value=trace_result)

        # OPT-02 Step 2: observations returns 2 results with scoped trace_ids (below MIN_SAMPLE_SIZE=10)
        obs_result = MagicMock()
        two_obs = [MagicMock(model="gpt-5.6-luna", trace_id=scoped_trace_ids[i % 2]) for i in range(2)]
        obs_result.data = two_obs
        langfuse.observations = MagicMock()
        langfuse.observations.get_many = AsyncMock(return_value=obs_result)

        monkeypatch.setattr("domains.lifecycle.router.get_action_item_by_id", mock_get_item)

        with pytest.raises(Exception) as exc_info:
            await apply_action_item(
                item_id=row["id"],
                project_id=row["project_id"],
                pool=pool,
                langfuse=langfuse,
            )
        # Should raise HTTPException 422
        exc = exc_info.value
        assert hasattr(exc, "status_code") and exc.status_code == 422
        detail = exc.detail
        assert detail["eval_status"] == "insufficient"
        assert "sample_size" in detail
        assert "required" in detail
        # Verify trace.list was called with project+feature tags (multi-tenancy check)
        langfuse.trace.list.assert_called_once()
        call_kwargs = langfuse.trace.list.call_args[1]
        tags = call_kwargs.get("tags", [])
        assert any("ae.project:" in t for t in tags), f"Expected ae.project tag in {tags}"
        assert any("ae.feature:" in t for t in tags), f"Expected ae.feature tag in {tags}"

    async def test_model_downgrade_apply_passes_to_cp_when_eval_clears(self, monkeypatch):
        """OPT-02: apply delegates to CP when sample_size >= MIN and mean_score >= threshold."""
        import os
        from domains.lifecycle.router import apply_action_item

        monkeypatch.setenv("MIN_SAMPLE_SIZE", "2")  # use small sample for test
        monkeypatch.setenv("AEP_CONTROL_PLANE_KEY", "test-cp-key")
        monkeypatch.setenv("AEP_EVAL_THRESHOLD", "0.7")
        monkeypatch.setenv("CONTROL_PLANE_URL", "http://localhost:8003")

        row = self._make_db_row()
        pool = AsyncMock()

        async def mock_get_item(pool, item_id, project_id):
            return row

        langfuse = MagicMock()

        # AI-03 gate: score passes
        eval_score_result = MagicMock()
        eval_score_result.data = [MagicMock(value=0.9)]

        # OPT-02 Step 1: trace.list returns 3 scoped traces
        scoped_trace_ids = [str(uuid.uuid4()) for _ in range(3)]
        trace_result = MagicMock()
        trace_result.data = [MagicMock(id=tid) for tid in scoped_trace_ids]
        langfuse.trace = MagicMock()
        langfuse.trace.list = AsyncMock(return_value=trace_result)

        # OPT-02 Step 2: observations returns 3 results matching scoped traces
        obs_result = MagicMock()
        obs_result.data = [MagicMock(model="gpt-5.6-luna", trace_id=scoped_trace_ids[i]) for i in range(3)]
        langfuse.observations = MagicMock()
        langfuse.observations.get_many = AsyncMock(return_value=obs_result)

        prod_score_result = MagicMock()
        prod_score_result.data = [MagicMock(value=0.85)]

        call_count = [0]

        async def get_many_side_effect(**kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                return eval_score_result  # AI-03 check
            return prod_score_result  # OPT-02 per-observation score

        langfuse.scores.get_many = AsyncMock(side_effect=get_many_side_effect)

        mock_cp_response = MagicMock()
        mock_cp_response.status_code = 200
        mock_cp_response.text = '{"status":"applied"}'

        monkeypatch.setattr("domains.lifecycle.router.get_action_item_by_id", mock_get_item)

        with monkeypatch.context() as m:
            import httpx
            m.setattr(httpx, "AsyncClient", MagicMock(
                return_value=MagicMock(
                    __aenter__=AsyncMock(return_value=MagicMock(
                        post=AsyncMock(return_value=mock_cp_response)
                    )),
                    __aexit__=AsyncMock(return_value=False),
                )
            ))
            result = await apply_action_item(
                item_id=row["id"],
                project_id=row["project_id"],
                pool=pool,
                langfuse=langfuse,
            )
        assert result.status == "applied"


# --- Fix B: dismiss guard + reopen (functional-gaps finding 13) -------------

def test_dismiss_applied_item_returns_409(test_client, mock_pool):
    """An APPLIED item must not be dismissable.

    Revert accepts status='applied' only, so dismissing a live item strands its
    gateway config with no API path back.
    """
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(quality_risk="none", status="applied")

    response = test_client.post(
        f"/action-items/{ITEM_ID}/dismiss",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 409
    assert "revert it before dismissing" in response.json()["detail"]


def test_dismiss_pending_eval_item_still_allowed(test_client, mock_pool):
    """Rejecting a recommendation that is still awaiting eval is legitimate."""
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(status="pending_eval")
    conn.execute.return_value = "UPDATE 1"

    response = test_client.post(
        f"/action-items/{ITEM_ID}/dismiss",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "dismissed"


def test_reopen_dismissed_item_returns_to_open(test_client, mock_pool):
    """A dismissed item can be resurrected; no conflicting live item exists."""
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    # First fetchrow: the item itself. Second: has_conflicting_live_item -> None.
    conn.fetchrow.side_effect = [
        _make_item_row(quality_risk="none", status="dismissed"),
        None,
    ]
    conn.execute.return_value = "UPDATE 1"

    response = test_client.post(
        f"/action-items/{ITEM_ID}/reopen",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "open"


def test_reopen_non_dismissed_item_returns_409(test_client, mock_pool):
    """Reopen is only valid from 'dismissed' — never from a live status."""
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.return_value = _make_item_row(quality_risk="none", status="applied")

    response = test_client.post(
        f"/action-items/{ITEM_ID}/reopen",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 409
    assert "only 'dismissed' items can be reopened" in response.json()["detail"]


def test_reopen_blocked_when_newer_item_covers_scope(test_client, mock_pool):
    """Reopening must not create a second card for the same (project, kind, scope)."""
    other_id = uuid.UUID("00000000-0000-0000-0000-0000000000ff")
    conn = mock_pool.acquire.return_value.__aenter__.return_value
    conn.fetchrow.side_effect = [
        _make_item_row(quality_risk="none", status="dismissed"),
        {"id": other_id},  # has_conflicting_live_item finds a live sibling
    ]

    response = test_client.post(
        f"/action-items/{ITEM_ID}/reopen",
        params={"project_id": str(PROJECT_ID)},
    )
    assert response.status_code == 409
    assert "would create a duplicate" in response.json()["detail"]
