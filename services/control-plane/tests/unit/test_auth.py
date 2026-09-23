"""Control Plane auth tests.

API key auth has been removed — the control plane is network-secured in self-hosted deployments.
The master key (X-AEP-Master-Key) still guards admin/bootstrap endpoints.
"""
from __future__ import annotations

import pytest


def test_health_exempt(test_client):
    """GET /health returns 200 with no credentials required."""
    resp = test_client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_master_key_required_for_project_upsert(test_client, monkeypatch):
    """POST /projects/upsert without valid X-AEP-Master-Key returns 401."""
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-master")
    resp = test_client.post(
        "/projects/upsert",
        json={"key": "test-project", "name": "Test"},
        headers={"X-AEP-Master-Key": "wrong-key"},
    )
    assert resp.status_code == 401
