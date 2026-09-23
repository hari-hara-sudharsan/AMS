"""Regression test for B7: when the Control Plane records an item as applied but
the live gateway push did NOT happen (managed gateway rejected / unreachable),
it returns a `warn`. AIE must SURFACE that warn to the dashboard instead of
silently returning a bare status='applied' (the dashboard would otherwise show
the optimization as live when the config was never pushed).
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import domains.lifecycle.router as ai


class _FakeAsyncClientCtx:
    """Stand-in for `async with httpx.AsyncClient(...) as cp_client`."""

    def __init__(self, client):
        self._client = client

    async def __aenter__(self):
        return self._client

    async def __aexit__(self, *exc):
        return False


def test_apply_surfaces_control_plane_warn(test_client, mock_pool, monkeypatch):
    proj_uuid = "11111111-1111-1111-1111-111111111111"
    item_id = "33333333-3333-3333-3333-333333333333"
    warn_msg = "gateway unreachable; item recorded as applied (config not pushed live)"

    row = {
        "id": item_id,
        "status": "open",
        "quality_risk": "none",  # skip eval gate
        "kind": "runaway_risk",  # generic _litellm_endpoint path on the CP side
        "scope": {"feature": "flight-search"},
        "payload": {},
        "project_id": proj_uuid,
    }
    monkeypatch.setattr(ai, "get_action_item_by_id", AsyncMock(return_value=row))
    monkeypatch.setattr(ai, "_resolve_project_id", AsyncMock(return_value=proj_uuid))

    cp_resp = MagicMock()
    cp_resp.status_code = 200
    cp_resp.json.return_value = {"id": item_id, "status": "applied", "warn": warn_msg}

    cp_client = MagicMock()
    cp_client.post = AsyncMock(return_value=cp_resp)
    monkeypatch.setattr(ai.httpx, "AsyncClient", lambda *a, **k: _FakeAsyncClientCtx(cp_client))

    resp = test_client.post(f"/action-items/{item_id}/apply")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "applied"
    assert body.get("warn") == warn_msg, f"CP warn dropped by AIE; got {body!r}"
