"""Unit tests for AEPOPALogger pre-call hook."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import httpx
from unittest.mock import AsyncMock, MagicMock, patch

from hooks.opa_hook import AEPOPALogger, PolicyDeniedError


def _make_data(model="tier-mid", tags=None, estimated_cost=0.0):
    return {
        "model": model,
        "messages": [{"role": "user", "content": "hello"}],
        "metadata": {
            "tags": tags or {"ae.team": "platform", "ae.feature": "search"},
            "estimated_cost_usd": estimated_cost,
        },
        "litellm_params": {},
    }


def _opa_response(allowed: bool):
    mock = MagicMock()
    mock.json.return_value = {"result": allowed}
    mock.raise_for_status = MagicMock()
    return mock


@pytest.mark.asyncio
class TestAEPOPALogger:

    def setup_method(self):
        self.hook = AEPOPALogger()

    async def test_non_completion_passes_through(self):
        """Embedding calls skip policy check entirely."""
        data = _make_data()
        result = await self.hook.async_pre_call_hook(None, None, data, call_type="embedding")
        assert result == data

    async def test_allow_returns_data_unchanged(self):
        """OPA allow=true → data returned unmodified."""
        data = _make_data()
        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(return_value=_opa_response(True))

            result = await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert result == data

    async def test_deny_raises_policy_denied_error(self):
        """OPA allow=false → PolicyDeniedError raised."""
        data = _make_data()
        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(return_value=_opa_response(False))

            with pytest.raises(PolicyDeniedError):
                await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

    async def test_opa_timeout_fails_open(self):
        """OPA timeout → fail-open, data returned unmodified."""
        data = _make_data()
        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))

            result = await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert result == data

    async def test_opa_network_error_fails_open(self):
        """OPA network error → fail-open, data returned unmodified."""
        data = _make_data()
        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=Exception("connection refused"))

            result = await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert result == data

    async def test_input_doc_uses_project_tag(self):
        """OPA input.project derived from ae.project tag."""
        data = _make_data(tags={"ae.team": "infra", "ae.feature": "ingest", "ae.project": "my-project"})
        captured_input = {}

        async def capture_post(url, json=None, **kwargs):
            captured_input.update(json.get("input", {}))
            return _opa_response(True)

        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=capture_post)

            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert captured_input["project"] == "my-project"
        assert captured_input["model"] == "tier-mid"

    async def test_missing_metadata_defaults_gracefully(self):
        """Data with no metadata key doesn't crash — defaults to project=default."""
        data = {"model": "tier-mid", "messages": [{"role": "user", "content": "hi"}], "litellm_params": {}}
        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(return_value=_opa_response(True))

            result = await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert result == data

    async def test_input_doc_accepts_langfuse_tag_list(self):
        """OPA accepts SDK/Langfuse tag-list metadata without losing ae.project."""
        data = _make_data(tags=["ae.team:infra", "ae.feature:ingest", "ae.project:my-project"])
        captured_input = {}

        async def capture_post(url, json=None, **kwargs):
            captured_input.update(json.get("input", {}))
            return _opa_response(True)

        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=capture_post)

            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert captured_input["project"] == "my-project"
        assert captured_input["tags"]["ae.team"] == "infra"

    async def test_input_doc_prefers_tags_dict(self):
        """tags_dict is the canonical policy representation when both forms exist."""
        data = _make_data(tags=["ae.project:from-list"])
        data["metadata"]["tags_dict"] = {"ae.project": "from-dict", "ae.team": "infra"}
        captured_input = {}

        async def capture_post(url, json=None, **kwargs):
            captured_input.update(json.get("input", {}))
            return _opa_response(True)

        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=capture_post)

            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert captured_input["project"] == "from-dict"

    async def test_input_doc_includes_usecase_tag(self):
        """OPA input.usecase derived from ae.usecase tag (topic guardrail signal)."""
        data = _make_data(tags={
            "ae.team": "platform", "ae.feature": "search", "ae.usecase": "customer-support",
        })
        captured_input = {}

        async def capture_post(url, json=None, **kwargs):
            captured_input.update(json.get("input", {}))
            return _opa_response(True)

        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=capture_post)

            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert captured_input["usecase"] == "customer-support"

    async def test_input_doc_usecase_none_when_tag_missing(self):
        """No ae.usecase tag -> input.usecase is None, not KeyError/crash."""
        data = _make_data(tags={"ae.team": "platform", "ae.feature": "search"})
        captured_input = {}

        async def capture_post(url, json=None, **kwargs):
            captured_input.update(json.get("input", {}))
            return _opa_response(True)

        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(side_effect=capture_post)

            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        assert captured_input["usecase"] is None

    async def test_reuses_opa_http_client(self):
        """Hot path keeps one pooled client per logger instance."""
        data = _make_data()
        with patch("hooks.opa_hook.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client_cls.return_value = mock_client
            mock_client.post = AsyncMock(return_value=_opa_response(True))

            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")
            await self.hook.async_pre_call_hook(None, None, data, call_type="completion")

        mock_client_cls.assert_called_once()
        assert mock_client.post.await_count == 2
