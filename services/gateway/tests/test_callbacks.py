"""Unit tests for gateway/callbacks.py AEPCompressionLogger / AEPGatewayLogger.

httpx.AsyncClient is mocked -- no real sidecar required.
Tests the hook's no-op, compress, and fallback behaviors.
Includes D-08 dual-condition tests: both aep_compress_enabled AND aep_eval_cleared
must be True for compression to activate (CLAUDE.md non-negotiable: no cost lever
without quality guardrail).

D-06 / D-09 tests: tag-inject, Rung-0 derivation, no-overwrite, and guardrail-abort.
"""
from __future__ import annotations

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Import PermissionDeniedError guarded so the test file still imports when litellm is absent
try:
    from litellm.exceptions import PermissionDeniedError as _PermissionDeniedError
except ImportError:
    class _PermissionDeniedError(Exception):  # type: ignore[no-redef]
        def __init__(self, message="", model="", llm_provider="", **_):
            super().__init__(message)


def _make_data(
    compress_enabled: bool = True,
    eval_cleared: bool = True,
    call_type: str = "completion",
    messages=None,
):
    """Build a LiteLLM data dict as passed to async_pre_call_hook."""
    if messages is None:
        messages = [{"role": "user", "content": "Summarize this very long document. " * 400}]
    return {
        "litellm_params": {
            "aep_compress_enabled": compress_enabled,
            "aep_eval_cleared": eval_cleared,
        },
        "messages": messages,
        "model": "tier-high",
    }


def _make_compress_response(compressed_text="short", original_tokens=100, compressed_tokens=50):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "compressed_text": compressed_text,
        "original_tokens": original_tokens,
        "compressed_tokens": compressed_tokens,
        "ratio_achieved": compressed_tokens / max(original_tokens, 1),
    }
    mock_resp.raise_for_status = MagicMock()
    return mock_resp


@pytest.mark.asyncio
async def test_hook_noop_when_compress_disabled():
    """Hook returns data unmodified when aep_compress_enabled=False."""
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    data = _make_data(compress_enabled=False, eval_cleared=True)
    original_messages = list(data["messages"])

    result = await logger.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=MagicMock(),
        data=data,
        call_type="completion",
    )

    assert result["messages"] == original_messages


@pytest.mark.asyncio
async def test_hook_noop_when_eval_not_cleared():
    """Hook returns data unmodified when aep_eval_cleared=False (D-08 quality guardrail).

    Compression must NOT activate without eval suite clearance -- CLAUDE.md non-negotiable:
    no cost lever ships without a quality guardrail.
    """
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    # aep_compress_enabled=True but aep_eval_cleared=False -> no-op
    data = _make_data(compress_enabled=True, eval_cleared=False)
    original_messages = list(data["messages"])

    result = await logger.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=MagicMock(),
        data=data,
        call_type="completion",
    )

    # Messages must be unchanged -- eval clearance missing means no compression
    assert result["messages"] == original_messages


@pytest.mark.asyncio
async def test_hook_noop_when_call_type_not_completion():
    """Hook returns data unmodified when call_type='embeddings' (Pitfall 3)."""
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    data = _make_data(compress_enabled=True, eval_cleared=True)
    original_messages = list(data["messages"])

    result = await logger.async_pre_call_hook(
        user_api_key_dict=MagicMock(),
        cache=MagicMock(),
        data=data,
        call_type="embeddings",
    )

    assert result["messages"] == original_messages


@pytest.mark.asyncio
async def test_hook_noop_in_monitor_mode(monkeypatch):
    """MONITOR-only mode skips compression even if optimization flags are set."""
    from callbacks import AEPCompressionLogger

    monkeypatch.setenv("AEP_MODE", "monitor")
    logger = AEPCompressionLogger()
    data = _make_data(compress_enabled=True, eval_cleared=True)
    original_messages = list(data["messages"])

    with patch("callbacks.httpx.AsyncClient") as mock_client_cls:
        result = await logger.async_pre_call_hook(
            user_api_key_dict=MagicMock(),
            cache=MagicMock(),
            data=data,
            call_type="completion",
        )

    assert result["messages"] == original_messages
    mock_client_cls.assert_not_called()


@pytest.mark.asyncio
async def test_hook_compresses_messages_when_enabled():
    """Hook replaces last user message content with compressed text when both flags True."""
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    data = _make_data(compress_enabled=True, eval_cleared=True)

    mock_resp = _make_compress_response(compressed_text="short compressed text")
    mock_client = MagicMock(post=AsyncMock(return_value=mock_resp))

    with patch("callbacks.httpx.AsyncClient", return_value=mock_client):
        result = await logger.async_pre_call_hook(
            user_api_key_dict=MagicMock(),
            cache=MagicMock(),
            data=data,
            call_type="completion",
        )

    # Last user message should be replaced with compressed text
    user_messages = [m for m in result["messages"] if m["role"] == "user"]
    assert user_messages[-1]["content"] == "short compressed text"


@pytest.mark.asyncio
async def test_hook_degrades_gracefully_on_sidecar_timeout():
    """Hook returns original data when sidecar times out (no blocking)."""
    import httpx
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    data = _make_data(compress_enabled=True, eval_cleared=True)
    original_messages = list(data["messages"])

    mock_client = MagicMock()
    mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))

    with patch("callbacks.httpx.AsyncClient", return_value=mock_client):
        result = await logger.async_pre_call_hook(
            user_api_key_dict=MagicMock(),
            cache=MagicMock(),
            data=data,
            call_type="completion",
        )

    # Messages must be unchanged -- timeout must NOT block or raise
    assert result["messages"] == original_messages


@pytest.mark.asyncio
async def test_hook_degrades_gracefully_on_sidecar_unavailable():
    """Hook returns original data when sidecar connection is refused."""
    import httpx
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    data = _make_data(compress_enabled=True, eval_cleared=True)
    original_messages = list(data["messages"])

    mock_client = MagicMock()
    mock_client.post = AsyncMock(side_effect=httpx.ConnectError("connection refused"))

    with patch("callbacks.httpx.AsyncClient", return_value=mock_client):
        result = await logger.async_pre_call_hook(
            user_api_key_dict=MagicMock(),
            cache=MagicMock(),
            data=data,
            call_type="completion",
        )

    assert result["messages"] == original_messages


# ---------------------------------------------------------------------------
# D-06 / D-09 tests: tag-inject, Rung-0 derivation, no-overwrite, guardrail
# These tests import AEPGatewayLogger (does not exist yet in Task 1 — RED state).
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tag_inject_adds_missing_tags():
    """After hook runs with empty metadata + no key_alias/key_meta, the
    always-derivable tags (env/service/project/model) are present.
    ae.team/ae.feature/ae.agent_name are NOT fabricated (OPA disabled, no
    "unknown" fallback) — they stay absent when key_meta has no real value."""
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]  # RED: does not exist yet

    logger_inst = AEPGatewayLogger()
    data = {
        "litellm_params": {},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "tier-high",
        "metadata": {},
    }

    result = await logger_inst.async_pre_call_hook(
        user_api_key_dict=MagicMock(metadata=None, key_alias=None),
        cache=AsyncMock(),
        data=data,
        call_type="completion",
    )

    tags = result["metadata"]["tags"]
    for key in ("ae.env", "ae.service", "ae.project", "ae.model"):
        assert key in tags, f"Missing tag: {key}"
    for key in ("ae.team", "ae.feature", "ae.agent_name"):
        assert key not in tags, f"Should not be fabricated: {key}"


@pytest.mark.asyncio
async def test_tag_inject_project_derives_from_key_alias_slug():
    """A caller with a key_alias but no key_meta.ae.project gets a slugified
    project from the alias (so it doesn't collapse into the excluded
    "default" project bucket) — same _SLUG_RE pattern as discovery_stamp_hook."""
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]

    logger_inst = AEPGatewayLogger()
    data = {
        "litellm_params": {},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "tier-mid",
        "metadata": {},
    }

    result = await logger_inst.async_pre_call_hook(
        user_api_key_dict=MagicMock(metadata=None, key_alias="Trip Concierge"),
        cache=AsyncMock(),
        data=data,
        call_type="completion",
    )

    tags = result["metadata"]["tags"]
    assert tags["ae.project"] == "trip-concierge"


@pytest.mark.asyncio
async def test_tag_inject_does_not_overwrite_sdk_tags():
    """When extra_body supplies ae.service='checkout-svc', the hook leaves it unchanged (setdefault)."""
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]

    logger_inst = AEPGatewayLogger()
    data = {
        "litellm_params": {},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "tier-high",
        "metadata": {"tags": {"ae.service": "checkout-svc"}},
    }

    result = await logger_inst.async_pre_call_hook(
        user_api_key_dict=MagicMock(metadata=None, key_alias="other-service"),
        cache=AsyncMock(),
        data=data,
        call_type="completion",
    )

    assert result["metadata"]["tags"]["ae.service"] == "checkout-svc"


@pytest.mark.asyncio
async def test_rung0_tag_derivation():
    """With AEP_ENV set in env and user_api_key_dict.key_alias='orders-api':
    - ae.env derives from AEP_ENV
    - ae.service falls back to key_alias
    - ae.model equals data['model']
    """
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]

    logger_inst = AEPGatewayLogger()
    data = {
        "litellm_params": {},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "gemini/gemini-2.5-pro",
        "metadata": {},
    }

    with patch.dict(os.environ, {"AEP_ENV": "staging", "AEP_SERVICE": "fallback-svc"}):
        key_dict = MagicMock(metadata=None, key_alias="orders-api")
        result = await logger_inst.async_pre_call_hook(
            user_api_key_dict=key_dict,
            cache=AsyncMock(),
            data=data,
            call_type="completion",
        )

    tags = result["metadata"]["tags"]
    assert tags["ae.env"] == "staging", f"Expected 'staging', got {tags['ae.env']}"
    assert tags["ae.service"] == "orders-api", f"Expected 'orders-api', got {tags['ae.service']}"
    assert tags.get("ae.model") == "gemini/gemini-2.5-pro", f"ae.model mismatch: {tags.get('ae.model')}"


@pytest.mark.asyncio
async def test_tag_inject_preserves_sdk_list_tags():
    """D-09 regression: the SDK sends tags as a LIST of 'k:v' strings — the only
    form LiteLLM promotes to Langfuse trace tags / SpendLogs request_tags.
    The hook must keep the list form AND keep every SDK-supplied value
    (2026-07-10 incident: dict-only parsing replaced the list with
    unknown/default junk, wiping cost attribution)."""
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]

    logger_inst = AEPGatewayLogger()
    sdk_tags = [
        "ae.project:insurance-claims",
        "ae.environment:prod",
        "ae.team:claims-ops",
        "ae.feature:policy-intake",
        "ae.usecase:claim-intake-parsing",
        "ae.agent_name:policy-intake-agent",
        "ae.task_id:task-123",
    ]
    data = {
        "litellm_params": {},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "tier-mid",
        "metadata": {"tags": list(sdk_tags)},
    }

    result = await logger_inst.async_pre_call_hook(
        user_api_key_dict=MagicMock(metadata=None, key_alias=None),
        cache=AsyncMock(),
        data=data,
        call_type="acompletion",
    )

    tags_out = result["metadata"]["tags"]
    assert isinstance(tags_out, list), f"list in must stay list out, got {type(tags_out)}"
    for original in sdk_tags:
        assert original in tags_out, f"SDK tag destroyed: {original}"
    # Fallback fill still adds gateway-derived tags for keys the SDK didn't send.
    assert any(t.startswith("ae.model:") for t in tags_out)
    assert any(t.startswith("ae.env:") for t in tags_out)
    # SDK values must NOT be overridden by defaults.
    assert "ae.project:default" not in tags_out
    assert "ae.team:unknown" not in tags_out
    assert "ae.feature:unknown" not in tags_out


@pytest.mark.asyncio
async def test_tag_inject_dict_form_still_returns_dict():
    """Back-compat: dict-form callers keep dict-form output (existing consumers)."""
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]

    logger_inst = AEPGatewayLogger()
    data = {
        "litellm_params": {},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "tier-low",
        "metadata": {"tags": {"ae.project": "proj-x"}},
    }

    result = await logger_inst.async_pre_call_hook(
        user_api_key_dict=MagicMock(metadata=None, key_alias=None),
        cache=AsyncMock(),
        data=data,
        call_type="acompletion",
    )

    tags_out = result["metadata"]["tags"]
    assert isinstance(tags_out, dict)
    assert tags_out["ae.project"] == "proj-x"


@pytest.mark.asyncio
async def test_guardrail_abort_on_max_iterations():
    """When aep_max_iterations=3 and DualCache reports count>=3 for task_id,
    the hook raises PermissionDeniedError (or compatible Exception) whose message
    contains 'max_iterations'; the returned data is never produced.
    """
    from callbacks import AEPGatewayLogger  # type: ignore[attr-defined]

    logger_inst = AEPGatewayLogger()
    data = {
        "litellm_params": {"aep_max_iterations": 3},
        "messages": [{"role": "user", "content": "hello"}],
        "model": "tier-high",
        "metadata": {"tags": {"ae.task_id": "task-abc-123"}},
    }

    cache_mock = AsyncMock()
    cache_mock.async_increment_cache = AsyncMock(return_value=4)  # over the cap of 3
    cache_mock.async_get_cache = AsyncMock(return_value=3)  # at limit (fallback path)

    with pytest.raises((_PermissionDeniedError, Exception)) as exc_info:
        await logger_inst.async_pre_call_hook(
            user_api_key_dict=MagicMock(metadata=None, key_alias=None),
            cache=cache_mock,
            data=data,
            call_type="completion",
        )

    assert "max_iterations" in str(exc_info.value).lower(), (
        f"Expected 'max_iterations' in exception message, got: {exc_info.value}"
    )


@pytest.mark.asyncio
async def test_hook_reuses_compressor_http_client():
    """Compression hot path keeps a pooled sidecar client per logger instance."""
    from callbacks import AEPCompressionLogger

    logger = AEPCompressionLogger()
    mock_resp = _make_compress_response(compressed_text="short compressed text")
    mock_client = MagicMock(post=AsyncMock(return_value=mock_resp))

    with patch("callbacks.httpx.AsyncClient", return_value=mock_client) as mock_client_cls:
        await logger.async_pre_call_hook(
            user_api_key_dict=MagicMock(),
            cache=MagicMock(),
            data=_make_data(compress_enabled=True, eval_cleared=True),
            call_type="completion",
        )
        await logger.async_pre_call_hook(
            user_api_key_dict=MagicMock(),
            cache=MagicMock(),
            data=_make_data(compress_enabled=True, eval_cleared=True),
            call_type="completion",
        )

    mock_client_cls.assert_called_once()
    assert mock_client.post.await_count == 2
