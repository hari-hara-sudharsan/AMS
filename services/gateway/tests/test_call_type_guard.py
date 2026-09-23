"""Regression: pre-call hooks MUST fire for call_type="acompletion".

LiteLLM's proxy passes the route type ("acompletion") to async_pre_call_hook for
chat completions (proxy_server.py routes chat via route_type="acompletion" and
common_request_processing forwards it as call_type). Hooks that guard on the
literal "completion" silently no-op on every proxied request — which deactivated
cache scoping, model override, and compression in production. See LOG.md 2026-07-09.
"""
from __future__ import annotations

import pytest

from hooks import cache_control_hook as cc


@pytest.fixture(autouse=True)
def _clean_state():
    cc._feature_cache_config.clear()
    cc._feature_model_override.clear()
    original = cc._state["startup_loaded"]
    cc._state["startup_loaded"] = True  # skip the Postgres startup load
    yield
    cc._feature_cache_config.clear()
    cc._feature_model_override.clear()
    cc._state["startup_loaded"] = original


def _data(feature: str) -> dict:
    return {
        "model": "tier-high",
        "messages": [{"role": "user", "content": "hi"}],
        "metadata": {"tags": {"ae.project": "proj", "ae.feature": feature}},
    }


@pytest.mark.parametrize("call_type", ["completion", "acompletion"])
async def test_model_override_fires_for_both_call_types(call_type):
    cc._feature_model_override["proj:feat"] = "tier-low"
    out = await cc.AEPModelOverrideLogger().async_pre_call_hook(
        None, None, _data("feat"), call_type
    )
    assert out["model"] == "tier-low"


@pytest.mark.parametrize("call_type", ["completion", "acompletion"])
async def test_cache_control_fires_for_both_call_types(call_type):
    cc._feature_cache_config["proj:feat"] = {"similarity_threshold": 0.9, "ttl": 60}
    out = await cc.AEPCacheControlLogger().async_pre_call_hook(
        None, None, _data("feat"), call_type
    )
    assert out["cache"] == {"similarity_threshold": 0.9, "ttl": 60}


async def test_cache_control_denies_cache_for_unenrolled_feature_acompletion():
    out = await cc.AEPCacheControlLogger().async_pre_call_hook(
        None, None, _data("other-feat"), "acompletion"
    )
    assert out["cache"] == {"no-cache": True, "no-store": True}


@pytest.mark.parametrize("call_type", ["embedding", "aembedding", "moderation"])
async def test_hooks_skip_non_completion_call_types(call_type):
    cc._feature_model_override["proj:feat"] = "tier-low"
    data = _data("feat")
    out = await cc.AEPModelOverrideLogger().async_pre_call_hook(None, None, data, call_type)
    assert out["model"] == "tier-high"
    assert "cache" not in out
