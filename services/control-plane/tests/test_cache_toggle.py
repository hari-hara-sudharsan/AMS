"""POST /cache/toggle — per-(project, feature) cache enrolment.

Replaces the previous D-12 suite, which asserted that this endpoint pushed
``litellm_params`` eval-gate flags plus ``cache_kwargs {no-cache, no-store}`` to an
untargeted LiteLLM ``/model/update``. That design is gone (functional-gaps finding 15):

  * The push had no project or feature, so one operator's toggle changed cache
    behaviour for every tenant.
  * Nothing was written to Postgres, so the manual path left no audit row and the
    gateway lost the setting on restart.
  * ``aep_cache_eval_cleared`` was derived from the caller's own request, i.e. the
    endpoint self-certified the quality gate.

The guarantee the old suite protected — that an un-cleared route serves no cached
responses — is preserved by a different mechanism, and asserted here: cache is
OPT-IN per (project, feature), and ``gateway/hooks/cache_control_hook.py`` injects
no-cache/no-store for anything not enrolled. So un-enrolling IS the suppression.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest


PROJECT_ID = str(uuid.UUID("00000000-0000-0000-0000-0000000000aa"))


def _key_row(key: str = "retail-banking"):
    """resolve_project_key() does session.execute(...).scalar_one_or_none()."""
    result = MagicMock()
    result.scalar_one_or_none = MagicMock(return_value=key)
    return result


def test_cache_toggle_persists_and_pushes_scoped_to_one_feature(test_client, mock_session, mock_litellm_client):
    """Enrolling writes Postgres, then pushes the SCOPED change to the gateway."""
    mock_session.execute = AsyncMock(return_value=_key_row())

    resp = test_client.post(
        "/cache/toggle",
        json={"project_id": PROJECT_ID, "feature": "chat", "enabled": True,
              "similarity_threshold": 0.95, "ttl": 600},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"status": "applied", "enabled": True, "feature": "chat"}

    mock_session.commit.assert_awaited()

    # Gateway push must target the internal scoped endpoint, not /model/update.
    args, kwargs = mock_litellm_client.post.await_args
    assert args[0] == "/internal/cache/update"
    assert kwargs["json"] == {
        "project": "retail-banking",
        "feature": "chat",
        "enabled": True,
        "similarity_threshold": 0.95,
        "ttl": 600,
    }


def test_cache_toggle_pushes_project_key_not_uuid(test_client, mock_session, mock_litellm_client):
    """The gateway keys its dicts by ae.project (the KEY); a UUID is silently inert."""
    mock_session.execute = AsyncMock(return_value=_key_row("acme-bank"))

    resp = test_client.post(
        "/cache/toggle",
        json={"project_id": PROJECT_ID, "feature": "chat", "enabled": True},
    )
    assert resp.status_code == 200
    pushed = mock_litellm_client.post.await_args.kwargs["json"]
    assert pushed["project"] == "acme-bank"
    assert pushed["project"] != PROJECT_ID


def test_cache_toggle_defaults_match_platform_not_ui(test_client, mock_session, mock_litellm_client):
    """Omitted threshold/ttl fall back to 0.92 / 3600 — the platform defaults.

    Guards against the 0.8 the Settings panel used to pre-fill, which silently
    loosened the cache.
    """
    mock_session.execute = AsyncMock(return_value=_key_row())

    resp = test_client.post(
        "/cache/toggle",
        json={"project_id": PROJECT_ID, "feature": "chat", "enabled": True},
    )
    assert resp.status_code == 200
    pushed = mock_litellm_client.post.await_args.kwargs["json"]
    assert pushed["similarity_threshold"] == 0.92
    assert pushed["ttl"] == 3600


def test_cache_toggle_disable_is_the_suppression(test_client, mock_session, mock_litellm_client):
    """Un-enrolling pushes enabled=False; the gateway then injects no-cache/no-store.

    This is the replacement for the old cache_kwargs suppression assertion.
    """
    mock_session.execute = AsyncMock(return_value=_key_row())

    resp = test_client.post(
        "/cache/toggle",
        json={"project_id": PROJECT_ID, "feature": "chat", "enabled": False},
    )
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False
    assert mock_litellm_client.post.await_args.kwargs["json"]["enabled"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"feature": "chat", "enabled": True},                                # no project_id
        {"project_id": PROJECT_ID, "enabled": True},                          # no feature
        {"project_id": PROJECT_ID, "feature": "", "enabled": True},           # blank feature
        {"project_id": PROJECT_ID, "feature": "   ", "enabled": True},        # whitespace feature
    ],
)
def test_cache_toggle_rejects_unscoped_requests(test_client, payload):
    """A toggle with no tenant scope must be rejected, not applied globally.

    A blank feature would produce the gateway key "<project>:" which never matches a
    real request — the toggle would report success and do nothing.
    """
    resp = test_client.post("/cache/toggle", json=payload)
    assert resp.status_code == 422


def test_cache_toggle_returns_500_when_postgres_fails(test_client, mock_session, mock_litellm_client):
    """Postgres is the source of truth here, so a commit failure must fail the request."""
    mock_session.execute = AsyncMock(return_value=_key_row())
    mock_session.commit = AsyncMock(side_effect=RuntimeError("pg down"))

    resp = test_client.post(
        "/cache/toggle",
        json={"project_id": PROJECT_ID, "feature": "chat", "enabled": True},
    )
    assert resp.status_code == 500
    mock_session.rollback.assert_awaited()
    # Must NOT have pushed a setting it failed to persist.
    mock_litellm_client.post.assert_not_awaited()


def test_cache_toggle_survives_gateway_push_failure(test_client, mock_session, mock_litellm_client):
    """A gateway push failure is non-fatal: the gateway reloads from Postgres on restart.

    Deliberate change from the old behaviour (502 on LiteLLM error) — it matches the
    action-item apply path, which has always treated /internal/* pushes as best-effort.
    """
    mock_session.execute = AsyncMock(return_value=_key_row())
    mock_litellm_client.post = AsyncMock(side_effect=RuntimeError("gateway unreachable"))

    resp = test_client.post(
        "/cache/toggle",
        json={"project_id": PROJECT_ID, "feature": "chat", "enabled": True},
    )
    assert resp.status_code == 200
    mock_session.commit.assert_awaited()
