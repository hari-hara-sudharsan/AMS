"""Unit tests for POST /compress endpoint.

PromptCompressor and the LiteLLM fallback client are mocked — these tests do NOT
load real models. The mock simulates the exact return structure of compress_prompt():
  {"compressed_prompt": str, "origin_tokens": int, "compressed_tokens": int, "ratio": str}
Note: ratio is a STRING in the real API (e.g. "2.0x"). ratio_achieved must be a float.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient


def _make_client(compressor=None, litellm_client=None):
    """Create TestClient with explicit app.state values."""
    from main import app
    app.state.compressor = compressor
    app.state.litellm_client = litellm_client
    return TestClient(app)


def _mock_llmlingua(origin_tokens=100, compressed_tokens=50):
    mock = MagicMock()
    mock.compress_prompt.return_value = {
        "compressed_prompt": "compressed text",
        "origin_tokens": origin_tokens,
        "compressed_tokens": compressed_tokens,
        "ratio": f"{origin_tokens / max(compressed_tokens, 1):.1f}x",  # string like "2.0x"
    }
    return mock


def _mock_litellm(compressed_text="litellm compressed text"):
    """Mock the LiteLLM proxy httpx client used by the fallback path.

    Mirrors httpx.AsyncClient: .post() is awaitable and returns a response whose
    .raise_for_status() is a no-op and .json() is an OpenAI-style chat completion.
    """
    response = MagicMock()
    response.raise_for_status = MagicMock()
    response.json.return_value = {"choices": [{"message": {"content": compressed_text}}]}

    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    return client


# ---------------------------------------------------------------------------
# Primary path — LLMLingua-2
# ---------------------------------------------------------------------------

def test_compress_returns_correct_schema():
    """POST /compress returns correct schema with all required fields."""
    client = _make_client(compressor=_mock_llmlingua(origin_tokens=100, compressed_tokens=50))

    resp = client.post("/compress", json={"text": "hello world long prompt", "target_ratio": 0.5})
    assert resp.status_code == 200
    body = resp.json()
    assert "compressed_text" in body
    assert "original_tokens" in body
    assert "compressed_tokens" in body
    assert "ratio_achieved" in body
    assert body["original_tokens"] == 100
    assert body["compressed_tokens"] == 50
    assert body["fallback_used"] is False


def test_compress_ratio_is_float():
    """ratio_achieved must be float (not the '2.0x' string from PromptCompressor)."""
    client = _make_client(compressor=_mock_llmlingua(origin_tokens=100, compressed_tokens=50))

    resp = client.post("/compress", json={"text": "some text", "target_ratio": 0.5})
    assert resp.status_code == 200
    ratio = resp.json()["ratio_achieved"]
    assert isinstance(ratio, float), f"ratio_achieved must be float, got {type(ratio)}: {ratio}"
    assert abs(ratio - 0.5) < 0.01


def test_compress_default_target_ratio():
    """POST /compress without target_ratio uses default 0.5."""
    mock_compressor = _mock_llmlingua()
    client = _make_client(compressor=mock_compressor)

    resp = client.post("/compress", json={"text": "some text"})
    assert resp.status_code == 200
    call_kwargs = mock_compressor.compress_prompt.call_args
    rate_value = call_kwargs.kwargs.get("rate") if call_kwargs.kwargs else None
    if rate_value is None and call_kwargs.args:
        rate_value = call_kwargs.args[1] if len(call_kwargs.args) > 1 else None
    assert rate_value == 0.5, f"Expected rate=0.5, got rate={rate_value}"


def test_compress_zero_origin_tokens_no_division_error():
    """ratio_achieved is 0.0 when origin_tokens=0 (no ZeroDivisionError)."""
    client = _make_client(compressor=_mock_llmlingua(origin_tokens=0, compressed_tokens=0))

    resp = client.post("/compress", json={"text": "", "target_ratio": 0.5})
    assert resp.status_code == 200
    assert resp.json()["ratio_achieved"] == 0.0


def test_health_returns_ok():
    """GET /health returns status ok plus engine-readiness fields."""
    client = _make_client(compressor=_mock_llmlingua())

    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["llmlingua2_loaded"] is True


# ---------------------------------------------------------------------------
# Fallback path — LiteLLM proxy
# ---------------------------------------------------------------------------

def test_compress_uses_litellm_when_llmlingua_not_loaded():
    """fallback_used=True when compressor is None but the LiteLLM proxy is available."""
    client = _make_client(compressor=None, litellm_client=_mock_litellm("short compressed"))

    resp = client.post("/compress", json={"text": "some long prompt text here", "target_ratio": 0.5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["fallback_used"] is True
    assert body["compressed_text"] == "short compressed"
    assert body["original_tokens"] > 0
    assert body["compressed_tokens"] > 0
    assert isinstance(body["ratio_achieved"], float)


def test_llm_fallback_tags_and_logs_as_aep_internal():
    """The LiteLLM fallback call must carry ae.project:default internal-machinery
    tags and must NOT suppress logging — its cost must be visible, not hidden."""
    litellm = _mock_litellm()
    client = _make_client(compressor=None, litellm_client=litellm)

    resp = client.post("/compress", json={"text": "hello world long prompt", "target_ratio": 0.5})
    assert resp.status_code == 200

    _, kwargs = litellm.post.call_args
    body = kwargs["json"]
    assert "no-log" not in body
    tags = body["metadata"]["tags"]
    assert "ae.project:default" in tags
    assert "ae.environment:internal" in tags
    assert "ae.team:aep-platform" in tags
    assert "ae.feature:compression" in tags


def test_compress_uses_litellm_when_llmlingua_raises():
    """fallback_used=True when compress_prompt raises and the LiteLLM proxy is available."""
    broken_compressor = MagicMock()
    broken_compressor.compress_prompt.side_effect = RuntimeError("CUDA OOM")
    client = _make_client(compressor=broken_compressor, litellm_client=_mock_litellm("litellm output"))

    resp = client.post("/compress", json={"text": "some text", "target_ratio": 0.5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["fallback_used"] is True
    assert body["compressed_text"] == "litellm output"


def test_compress_503_when_both_unavailable():
    """503 when LLMLingua-2 not loaded AND no LiteLLM proxy client."""
    client = _make_client(compressor=None, litellm_client=None)

    resp = client.post("/compress", json={"text": "some text", "target_ratio": 0.5})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "LLMLingua-2" in detail
    assert "LITELLM" in detail.upper()


def test_compress_503_when_llmlingua_raises_and_no_litellm():
    """503 when compress_prompt raises AND no LiteLLM fallback configured."""
    broken_compressor = MagicMock()
    broken_compressor.compress_prompt.side_effect = RuntimeError("model error")
    client = _make_client(compressor=broken_compressor, litellm_client=None)

    resp = client.post("/compress", json={"text": "text", "target_ratio": 0.5})
    assert resp.status_code == 503


def test_litellm_fallback_respects_target_ratio():
    """The LiteLLM fallback prompt includes the target ratio percentage."""
    litellm_client = _mock_litellm("short")
    client = _make_client(compressor=None, litellm_client=litellm_client)

    resp = client.post("/compress", json={"text": "some words here in text", "target_ratio": 0.3})
    assert resp.status_code == 200
    # The user message sent to the proxy must contain the target percentage.
    call_args = litellm_client.post.call_args
    payload = call_args.kwargs.get("json", {})
    user_content = " ".join(m.get("content", "") for m in payload.get("messages", []))
    assert "30%" in user_content


# ---------------------------------------------------------------------------
# Anti-fabrication phrase protection
# ---------------------------------------------------------------------------

def test_llmlingua_receives_force_tokens_for_detected_phrase():
    """When input contains an anti-fabrication phrase, compress_prompt is called
    with force_tokens including that phrase (protects it from being stripped)."""
    mock_compressor = _mock_llmlingua()
    client = _make_client(compressor=mock_compressor)

    text = "If a fact is unavailable, explicitly mark it as missing rather than inventing."
    resp = client.post("/compress", json={"text": text, "target_ratio": 0.5})
    assert resp.status_code == 200

    call_kwargs = mock_compressor.compress_prompt.call_args.kwargs
    force_tokens = call_kwargs.get("force_tokens")
    assert force_tokens is not None
    assert "rather than inventing" in force_tokens
    assert "explicitly mark it as missing" in force_tokens


def test_llmlingua_force_tokens_empty_when_no_phrase_present():
    """No anti-fabrication phrase in the input → force_tokens is an empty list."""
    mock_compressor = _mock_llmlingua()
    client = _make_client(compressor=mock_compressor)

    resp = client.post("/compress", json={"text": "just an ordinary prompt", "target_ratio": 0.5})
    assert resp.status_code == 200

    call_kwargs = mock_compressor.compress_prompt.call_args.kwargs
    assert call_kwargs.get("force_tokens") == []


def test_litellm_fallback_prompt_includes_phrase_preservation_instruction():
    """The LiteLLM fallback prompt tells the model to preserve detected phrases verbatim."""
    litellm_client = _mock_litellm("short compressed")
    client = _make_client(compressor=None, litellm_client=litellm_client)

    text = "Do not invent values. If unavailable, explicitly mark it as missing."
    resp = client.post("/compress", json={"text": text, "target_ratio": 0.5})
    assert resp.status_code == 200

    call_args = litellm_client.post.call_args
    payload = call_args.kwargs.get("json", {})
    user_content = " ".join(m.get("content", "") for m in payload.get("messages", []))
    assert "preserve these exact instructions verbatim" in user_content
    assert "do not invent" in user_content
    assert "explicitly mark it as missing" in user_content


def test_litellm_fallback_prompt_omits_phrase_instruction_when_none_detected():
    """No anti-fabrication phrase present → no preservation instruction is injected."""
    litellm_client = _mock_litellm("short")
    client = _make_client(compressor=None, litellm_client=litellm_client)

    resp = client.post("/compress", json={"text": "an unrelated prompt", "target_ratio": 0.5})
    assert resp.status_code == 200

    call_args = litellm_client.post.call_args
    payload = call_args.kwargs.get("json", {})
    user_content = " ".join(m.get("content", "") for m in payload.get("messages", []))
    assert "preserve these exact instructions verbatim" not in user_content
