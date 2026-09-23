"""B3: OPA hook must not silently allow when the policy engine can't be trusted.

- A malformed OPA response (no `result`) now DENIES (was default-allow).
- On OPA outage: fail-OPEN by default (availability) but fail-CLOSED when
  OPA_FAIL_CLOSED is set.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
import pytest
from unittest.mock import AsyncMock, MagicMock

import hooks.opa_hook as opa_mod
from hooks.opa_hook import AEPOPALogger, PolicyDeniedError


def _data():
    return {
        "model": "tier-mid",
        "messages": [{"role": "user", "content": "hi"}],
        "metadata": {"tags": {"ae.team": "platform", "ae.feature": "search"}},
        "litellm_params": {},
    }


def _client(resp=None, exc=None):
    c = MagicMock()
    c.post = AsyncMock(side_effect=exc) if exc else AsyncMock(return_value=resp)
    return c


@pytest.mark.asyncio
class TestB3OpaFailMode:
    def setup_method(self):
        self.hook = AEPOPALogger()

    async def test_malformed_response_denies(self):
        resp = MagicMock()
        resp.json.return_value = {}  # no "result" key
        resp.raise_for_status = MagicMock()
        self.hook._get_client = lambda: _client(resp=resp)
        with pytest.raises(PolicyDeniedError):
            await self.hook.async_pre_call_hook(None, None, _data(), "completion")

    async def test_timeout_fails_open_by_default(self, monkeypatch):
        monkeypatch.setattr(opa_mod, "_OPA_FAIL_CLOSED", False)
        self.hook._get_client = lambda: _client(exc=httpx.TimeoutException("t"))
        out = await self.hook.async_pre_call_hook(None, None, _data(), "completion")
        assert isinstance(out, dict)  # allowed (returns data)

    async def test_timeout_fails_closed_when_configured(self, monkeypatch):
        monkeypatch.setattr(opa_mod, "_OPA_FAIL_CLOSED", True)
        self.hook._get_client = lambda: _client(exc=httpx.TimeoutException("t"))
        with pytest.raises(PolicyDeniedError):
            await self.hook.async_pre_call_hook(None, None, _data(), "completion")
