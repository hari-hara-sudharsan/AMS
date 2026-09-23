"""Unit tests for hooks/discovery_stamp_hook.py + the callbacks.py capture
signals (ADR-0014 no-SDK discovery).

No network: the CP mapping is injected directly into the sys-anchored state.
"""
from __future__ import annotations

import hashlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from hooks import discovery_stamp_hook as dsh

_PROMPT = "You are a fraud detection analyst for a bank. Flag suspicious transactions."
_FP = dsh.fingerprint_system_prompt(_PROMPT)
_TAGS = {
    "ae.project": "acme-bank",
    "ae.environment": "production",
    "ae.team": "risk",
    "ae.feature": "fraud-detection",
    "ae.usecase": "analysis",
    "ae.agent_name": "fraud-bot",
}


@pytest.fixture(autouse=True)
def _clean_state():
    """Isolate the sys-anchored mapping/state between tests."""
    old = dict(dsh._state)
    dsh._state["mapping"] = {}
    dsh._state["last_sync"] = 0.0
    dsh._state["sync_task"] = None
    dsh._state["source"] = None
    dsh._state["seeded"] = True  # suppress the one-time startup seed (network)
    yield
    dsh._state.update(old)


def _data(messages=None, metadata=None):
    d = {
        "messages": messages or [
            {"role": "system", "content": _PROMPT},
            {"role": "user", "content": "check tx 42"},
        ],
        "model": "tier-mid",
    }
    if metadata is not None:
        d["metadata"] = metadata
    return d


def test_fingerprint_normalization_parity_contract():
    """The gateway fingerprint MUST equal sha256 of the documented
    normalization (lowercase, volatile tokens replaced, whitespace collapsed)
    — the AIE job (discovery/_fingerprint.py) implements the same contract."""
    raw = "You ARE   a Fraud\nagent. Session 123e4567-e89b-12d3-a456-426614174000 on 2026-07-17"
    expected_norm = "you are a fraud agent. session <uuid> on <dt>"
    assert dsh.normalize_system_prompt(raw) == expected_norm
    assert dsh.fingerprint_system_prompt(raw) == hashlib.sha256(
        expected_norm.encode("utf-8")
    ).hexdigest()


@pytest.mark.asyncio
async def test_stamp_list_form_tags_added():
    dsh._state["mapping"] = {_FP: _TAGS}
    dsh._state["last_sync"] = float("inf")  # suppress background sync
    data = _data(metadata={"tags": ["some:passthrough"]})
    logger = dsh.AEPDiscoveryStampLogger()
    result = await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "acompletion")
    tags = result["metadata"]["tags"]
    assert "ae.project:acme-bank" in tags
    assert "ae.agent_name:fraud-bot" in tags
    assert "some:passthrough" in tags
    assert result["metadata"]["tags_dict"]["ae.team"] == "risk"


@pytest.mark.asyncio
async def test_sdk_tags_always_win():
    """First-writer-wins: caller/SDK-supplied tag keys are never overwritten."""
    dsh._state["mapping"] = {_FP: _TAGS}
    dsh._state["last_sync"] = float("inf")
    data = _data(metadata={"tags": ["ae.project:sdk-project"]})
    logger = dsh.AEPDiscoveryStampLogger()
    result = await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "completion")
    tags = result["metadata"]["tags"]
    assert "ae.project:sdk-project" in tags
    assert "ae.project:acme-bank" not in tags
    assert "ae.team:risk" in tags  # gaps still filled


@pytest.mark.asyncio
async def test_unknown_fingerprint_gets_partial_fallback_identity():
    """First-contact bootstrap: unknown fingerprints get ONLY ae.project
    (from key alias) + ae.environment stamped — OPA is disabled, so team/
    feature/usecase/agent_name are left unset rather than faked as
    "unknown"; the traffic is still discoverable via its capture signals."""
    logger = dsh.AEPDiscoveryStampLogger()
    dsh._state["last_sync"] = float("inf")
    key_dict = MagicMock()
    key_dict.key_alias = "Trip Concierge"
    # Empty mapping.
    data = _data(metadata={"tags": []})
    await logger.async_pre_call_hook(key_dict, MagicMock(), data, "completion")
    tags = data["metadata"]["tags"]
    assert "ae.project:trip-concierge" in tags
    assert not any(t.startswith("ae.team:") for t in tags)
    assert not any(t.startswith("ae.feature:") for t in tags)
    assert "ae.team" not in data["metadata"]["tags_dict"]
    # Mapping present but fingerprint unknown → same partial fallback.
    dsh._state["mapping"] = {"deadbeef": _TAGS}
    data2 = _data()
    await logger.async_pre_call_hook(key_dict, MagicMock(), data2, "completion")
    assert data2["metadata"]["tags_dict"]["ae.project"] == "trip-concierge"


@pytest.mark.asyncio
async def test_fallback_without_alias_uses_default_and_sdk_tags_win():
    logger = dsh.AEPDiscoveryStampLogger()
    dsh._state["last_sync"] = float("inf")
    key_dict = MagicMock()
    key_dict.key_alias = None
    data = _data(metadata={"tags": ["ae.project:sdk-project", "ae.team:payments"]})
    await logger.async_pre_call_hook(key_dict, MagicMock(), data, "completion")
    tags = data["metadata"]["tags"]
    assert "ae.project:default" not in tags     # SDK project wins
    assert "ae.team:payments" in tags           # SDK team wins, still present
    assert not any(t.startswith("ae.feature:") for t in tags)  # no fake fill


@pytest.mark.asyncio
async def test_fallback_without_metadata_creates_list_form_tags():
    """A bare no-SDK call (no metadata at all) must get LIST-form tags —
    LiteLLM only promotes list-form to Langfuse trace tags; dict-form loses
    every ae.* tag downstream (live regression 2026-07-20)."""
    logger = dsh.AEPDiscoveryStampLogger()
    dsh._state["last_sync"] = float("inf")
    key_dict = MagicMock()
    key_dict.key_alias = "trip-concierge"
    data = _data()  # no metadata key at all
    await logger.async_pre_call_hook(key_dict, MagicMock(), data, "completion")
    tags = data["metadata"]["tags"]
    assert isinstance(tags, list)
    assert "ae.project:trip-concierge" in tags
    assert not any(t.startswith("ae.team:") for t in tags)


@pytest.mark.asyncio
async def test_fallback_preserves_caller_dict_form():
    """Callers that explicitly send dict-form tags keep dict form (hook-6 rule)."""
    logger = dsh.AEPDiscoveryStampLogger()
    dsh._state["last_sync"] = float("inf")
    key_dict = MagicMock()
    key_dict.key_alias = None
    data = _data(metadata={"tags": {"ae.project": "sdk-project"}})
    await logger.async_pre_call_hook(key_dict, MagicMock(), data, "completion")
    tags = data["metadata"]["tags"]
    assert isinstance(tags, dict)
    assert tags["ae.project"] == "sdk-project"
    assert "ae.team" not in tags


@pytest.mark.asyncio
async def test_fallback_stamp_can_be_disabled(monkeypatch):
    monkeypatch.setenv("AEP_DISCOVERY_FALLBACK_STAMP", "false")
    logger = dsh.AEPDiscoveryStampLogger()
    dsh._state["last_sync"] = float("inf")
    data = _data()
    assert await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "completion") == data
    assert "metadata" not in data


@pytest.mark.asyncio
async def test_non_completion_call_types_skipped():
    dsh._state["mapping"] = {_FP: _TAGS}
    dsh._state["last_sync"] = float("inf")
    logger = dsh.AEPDiscoveryStampLogger()
    data = _data()
    await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "embedding")
    assert "metadata" not in data


@pytest.mark.asyncio
async def test_fail_open_on_internal_error():
    """Any internal error returns data unchanged — never raises, never blocks."""
    dsh._state["mapping"] = {_FP: _TAGS}
    dsh._state["last_sync"] = float("inf")
    logger = dsh.AEPDiscoveryStampLogger()
    data = _data()
    with patch.object(dsh, "fingerprint_system_prompt", side_effect=RuntimeError("boom")):
        result = await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "completion")
    assert result is data


@pytest.mark.asyncio
async def test_refresh_mapping_replaces_on_success_and_keeps_stale_on_failure(monkeypatch):
    monkeypatch.setenv("CONTROL_PLANE_URL", "http://cp.test:8003")
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = [
        {"fingerprint": "f1", "project_key": "p", "tags": {"ae.project": "p"}, "confidence": 0.9},
    ]
    client = AsyncMock()
    client.get = AsyncMock(return_value=resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    with patch.object(dsh.httpx, "AsyncClient", return_value=client):
        await dsh._refresh_mapping()
    assert dsh._state["mapping"] == {"f1": {"ae.project": "p"}}

    # CP outage → stale map kept (fail-open).
    client.get = AsyncMock(side_effect=RuntimeError("cp down"))
    monkeypatch.delenv("DATABASE_URL", raising=False)  # no DB fallback either
    with patch.object(dsh.httpx, "AsyncClient", return_value=client):
        await dsh._refresh_mapping()
    assert dsh._state["mapping"] == {"f1": {"ae.project": "p"}}


# ---------------------------------------------------------------------------
# Direct-Postgres fallback (CP unreachable) + startup seed
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_refresh_mapping_falls_back_to_postgres_when_cp_down(monkeypatch):
    monkeypatch.setenv("CONTROL_PLANE_URL", "http://cp.test:8003")
    db_mapping = {"f-db": dict(_TAGS)}
    with patch.object(dsh, "_fetch_mapping_from_cp", AsyncMock(return_value=None)), \
         patch.object(dsh, "_fetch_mapping_from_db", AsyncMock(return_value=db_mapping)):
        await dsh._refresh_mapping()
    assert dsh._state["mapping"] == db_mapping
    assert dsh._state["source"] == "db"


@pytest.mark.asyncio
async def test_db_fallback_can_be_disabled(monkeypatch):
    monkeypatch.setenv("AEP_DISCOVERY_DB_FALLBACK", "false")
    db_fetch = AsyncMock(return_value={"f-db": dict(_TAGS)})
    with patch.object(dsh, "_fetch_mapping_from_cp", AsyncMock(return_value=None)), \
         patch.object(dsh, "_fetch_mapping_from_db", db_fetch):
        await dsh._refresh_mapping()
    db_fetch.assert_not_awaited()
    assert dsh._state["mapping"] == {}


@pytest.mark.asyncio
async def test_cp_wins_over_db_when_both_available():
    cp_mapping = {"f-cp": dict(_TAGS)}
    with patch.object(dsh, "_fetch_mapping_from_cp", AsyncMock(return_value=cp_mapping)), \
         patch.object(dsh, "_fetch_mapping_from_db", AsyncMock(return_value={"f-db": {}})):
        await dsh._refresh_mapping()
    assert dsh._state["mapping"] == cp_mapping
    assert dsh._state["source"] == "cp"


@pytest.mark.asyncio
async def test_first_request_seeds_mapping_before_stamping():
    """The one-time seed must run BEFORE the first request is stamped, so a
    known fingerprint gets its real identity instead of the fallback."""
    dsh._state["seeded"] = False

    async def _fake_refresh():
        dsh._state["mapping"] = {_FP: _TAGS}

    data = _data(metadata={"tags": []})
    logger = dsh.AEPDiscoveryStampLogger()
    with patch.object(dsh, "_refresh_mapping", _fake_refresh):
        result = await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "acompletion")
    assert dsh._state["seeded"] is True
    assert "ae.agent_name:fraud-bot" in result["metadata"]["tags"]


# ---------------------------------------------------------------------------
# "unknown" is not a writer (fallback-stamp healing)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_unknown_list_tags_are_overwritten_by_discovered_identity():
    """A previously fallback-stamped 'k:unknown' tag must not block the real
    discovered value — it is dropped and restamped."""
    dsh._state["mapping"] = {_FP: _TAGS}
    dsh._state["last_sync"] = float("inf")
    data = _data(metadata={"tags": [
        "ae.project:trip-concierge",  # real value — must be kept (first-writer-wins)
        "ae.team:unknown",
        "ae.agent_name:unknown",
    ]})
    logger = dsh.AEPDiscoveryStampLogger()
    result = await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "acompletion")
    tags = result["metadata"]["tags"]
    assert "ae.project:trip-concierge" in tags
    assert "ae.project:acme-bank" not in tags
    assert "ae.team:risk" in tags
    assert "ae.team:unknown" not in tags
    assert "ae.agent_name:fraud-bot" in tags
    assert "ae.agent_name:unknown" not in tags


@pytest.mark.asyncio
async def test_unknown_dict_tags_are_overwritten_by_discovered_identity():
    dsh._state["mapping"] = {_FP: _TAGS}
    dsh._state["last_sync"] = float("inf")
    data = _data(metadata={"tags": {"ae.team": "unknown", "ae.project": "trip-concierge"}})
    logger = dsh.AEPDiscoveryStampLogger()
    result = await logger.async_pre_call_hook(MagicMock(), MagicMock(), data, "completion")
    tags = result["metadata"]["tags"]
    assert tags["ae.team"] == "risk"
    assert tags["ae.project"] == "trip-concierge"
    assert result["metadata"]["tags_dict"]["ae.team"] == "risk"


@pytest.mark.asyncio
async def test_unknown_fallback_does_not_clobber_when_no_real_identity():
    """When the fingerprint is UNKNOWN, the partial fallback entry has no
    ae.team key at all, so a pre-existing 'k:unknown' tag (e.g. left over
    from before OPA was disabled, or replayed by a retrying client) is
    neither healed nor duplicated — the "unknown is not a writer" healing
    logic only fires when the fallback/discovered entry actually supplies a
    replacement value."""
    dsh._state["mapping"] = {}
    dsh._state["last_sync"] = float("inf")
    key_dict = MagicMock()
    key_dict.key_alias = "trip-concierge"
    data = _data(metadata={"tags": ["ae.team:unknown"]})
    logger = dsh.AEPDiscoveryStampLogger()
    result = await logger.async_pre_call_hook(key_dict, MagicMock(), data, "acompletion")
    tags = result["metadata"]["tags"]
    assert tags.count("ae.team:unknown") == 1


# ---------------------------------------------------------------------------
# callbacks.py capture signals
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_callbacks_stamps_capture_signals():
    from callbacks import AEPCompressionLogger

    key_dict = MagicMock()
    key_dict.metadata = {}
    key_dict.key_alias = "acme-bank"
    data = {
        "messages": [{"role": "user", "content": "hi"}],
        "model": "tier-mid",
        "litellm_params": {},
        "metadata": {"tags": []},
        "proxy_server_request": {
            "url": "http://llm.prod.acme.com/v1/chat/completions",
            "headers": {
                "X-Forwarded-For": "52.170.10.10, 10.0.0.1",
                "Host": "llm.prod.acme.com",
                "User-Agent": "openai-python/1.40",
            },
        },
    }
    logger = AEPCompressionLogger()
    result = await logger.async_pre_call_hook(key_dict, MagicMock(), data, "completion")
    tags = result["metadata"]["tags"]
    assert "ae.client_ip:52.170.10.10" in tags
    assert "ae.client_host:llm.prod.acme.com" in tags
    assert "ae.key_alias:acme-bank" in tags
    assert any(t.startswith("ae.user_agent:openai-python") for t in tags)


@pytest.mark.asyncio
async def test_callbacks_capture_absent_signals_stamp_nothing():
    """No proxy_server_request / alias → no ae.client_* noise tags."""
    from callbacks import AEPCompressionLogger

    key_dict = MagicMock()
    key_dict.metadata = {}
    key_dict.key_alias = None
    data = {
        "messages": [{"role": "user", "content": "hi"}],
        "model": "tier-mid",
        "litellm_params": {},
        "metadata": {"tags": []},
    }
    logger = AEPCompressionLogger()
    result = await logger.async_pre_call_hook(key_dict, MagicMock(), data, "completion")
    tags = result["metadata"]["tags"]
    assert not any(t.startswith(("ae.client_ip", "ae.client_host", "ae.user_agent", "ae.key_alias")) for t in tags)
