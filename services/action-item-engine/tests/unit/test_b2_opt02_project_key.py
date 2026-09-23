"""Regression test for B2: OPT-02 model_downgrade eval gate must scope Langfuse
traces by the project KEY (the value the SDK tags traces with), not the raw
project UUID. Scoping by the UUID returns zero traces, so the production-score
gate either blocks the lever forever (false-negative) or, with MIN_SAMPLE_SIZE=0,
passes a downgrade with zero quality evidence (false-positive).

See packages/ae-sdk/ae/_baggage.py (ae.project tag = project key) and the
correct eval-preview scoping at routers/action_items.py:491-498.
"""
from __future__ import annotations

from unittest.mock import AsyncMock

import domains.lifecycle.router as ai


def test_opt02_scopes_model_downgrade_traces_by_project_key_not_uuid(
    test_client, mock_langfuse, mock_pool, monkeypatch
):
    proj_uuid = "11111111-1111-1111-1111-111111111111"
    proj_key = "travel-planning"
    item_id = "22222222-2222-2222-2222-222222222222"

    row = {
        "id": item_id,
        "status": "open",
        "quality_risk": "none",  # skip check_eval_gate so OPT-02 is isolated
        "kind": "model_downgrade",
        "scope": {"feature": "flight-search"},
        "payload": {"candidate_model": "gpt-5.6-luna"},
        "project_id": proj_uuid,
    }
    monkeypatch.setattr(ai, "get_action_item_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(ai, "_resolve_project_id", AsyncMock(return_value=proj_uuid))
    # High floor so the (correctly) empty scope yields 422 and never reaches the
    # Control Plane push — this test only inspects the trace.list scoping tag.
    monkeypatch.setenv("MIN_SAMPLE_SIZE", "10")

    # The project-key resolution query (SELECT key FROM projects WHERE id=$1).
    conn = AsyncMock()
    conn.fetchrow = AsyncMock(return_value={"key": proj_key})
    mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)

    test_client.post(f"/action-items/{item_id}/apply")

    assert mock_langfuse.trace.list.await_count >= 1, "OPT-02 never scoped traces"
    tags = mock_langfuse.trace.list.await_args.kwargs["tags"]
    assert f"ae.project:{proj_key}" in tags, f"expected KEY-scoped tag, got {tags}"
    assert f"ae.project:{proj_uuid}" not in tags, f"UUID leaked into scope tag: {tags}"
