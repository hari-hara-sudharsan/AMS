"""Unit tests for rules._model_registry — the gateway-derived model registry.

Proves the AIE is model-agnostic: tier/pricing truth comes from /model/info
entries (any provider), with the static tables as fail-open fallback.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from rules import _model_registry
from rules._model_registry import ModelRegistry, build_registry, get_registry


def _entry(alias, underlying, tier=None, in_cost=None, out_cost=None, nested=True, mode=None):
    mi: dict = {}
    if mode:
        mi["mode"] = mode
    fields = {}
    if tier is not None:
        fields["tier_name"] = tier
    if in_cost is not None:
        fields["input_cost_per_token"] = in_cost
    if out_cost is not None:
        fields["output_cost_per_token"] = out_cost
    if nested:
        mi["metadata"] = fields
    else:
        mi.update(fields)
    return {"model_name": alias, "litellm_params": {"model": underlying}, "model_info": mi}


# A customer deployment with entirely non-GPT models (Anthropic via Bedrock).
CLAUDE_ENTRIES = [
    _entry("tier-high", "bedrock/claude-opus-9", tier="high", in_cost=1.5e-05, out_cost=7.5e-05),
    _entry("tier-mid", "bedrock/claude-sonnet-9", tier="mid", in_cost=3e-06, out_cost=1.5e-05),
    _entry("tier-low", "bedrock/claude-haiku-9", tier="low", in_cost=8e-07, out_cost=4e-06),
    # direct alias without tier_name — must inherit via shared underlying model
    _entry("claude-sonnet-9", "bedrock/claude-sonnet-9", in_cost=3e-06, out_cost=1.5e-05),
    # embedding model must be ignored
    _entry("embedder", "bedrock/titan-embed", in_cost=1e-07, out_cost=0.0, mode="embedding"),
]


class TestBuildRegistry:
    def test_non_gpt_frontier_detected(self):
        reg = build_registry(CLAUDE_ENTRIES)
        assert reg.source == "gateway"
        assert reg.tier_ladder == ["tier-high", "tier-mid", "tier-low"]
        assert reg.tier_of("bedrock/claude-opus-9") == "tier-high"
        assert reg.tier_of("claude-opus-9") == "tier-high"  # provider prefix stripped
        assert reg.is_frontier("bedrock/claude-opus-9")
        assert not reg.is_frontier("claude-haiku-9")

    def test_candidate_tiers_below_cheapest_first(self):
        reg = build_registry(CLAUDE_ENTRIES)
        assert reg.candidate_tiers_below("bedrock/claude-opus-9") == ["tier-low", "tier-mid"]
        assert reg.candidate_tiers_below("claude-haiku-9") == []
        assert reg.candidate_tiers_below("unknown-model") == []

    def test_pricing_from_metadata(self):
        reg = build_registry(CLAUDE_ENTRIES)
        assert reg.pricing_for("tier-mid", (0, 0)) == (3e-06, 1.5e-05)
        assert reg.pricing_for("claude-sonnet-9", (0, 0)) == (3e-06, 1.5e-05)
        # unknown model → caller default (conservative floor)
        assert reg.pricing_for("gpt-5.6-terra", (1.0, 2.0)) == (1.0, 2.0)

    def test_alias_inherits_tier_via_underlying(self):
        reg = build_registry(CLAUDE_ENTRIES)
        assert reg.tier_of("claude-sonnet-9") == "tier-mid"

    def test_flat_model_info_shape_accepted(self):
        entries = [
            _entry("tier-high", "azure/foo", tier="high", in_cost=5e-06, out_cost=1.5e-05, nested=False),
            _entry("tier-low", "azure/bar", tier="low", in_cost=1e-07, out_cost=4e-07, nested=False),
        ]
        reg = build_registry(entries)
        assert reg.tier_ladder == ["tier-high", "tier-low"]
        assert reg.pricing_for("foo", (0, 0)) == (5e-06, 1.5e-05)

    def test_frontier_model_and_judge(self):
        reg = build_registry(CLAUDE_ENTRIES)
        assert reg.frontier_model() == "claude-opus-9"
        assert reg.judge_model() == "tier-mid"

    def test_judge_falls_back_to_cheapest_without_mid(self):
        entries = [
            _entry("tier-high", "x/a", tier="high", in_cost=1e-05, out_cost=2e-05),
            _entry("tier-low", "x/b", tier="low", in_cost=1e-07, out_cost=2e-07),
        ]
        assert build_registry(entries).judge_model() == "tier-low"

    def test_tierless_config_yields_empty_ladder(self):
        entries = [_entry("some-model", "openai/some-model", in_cost=1e-06, out_cost=2e-06)]
        reg = build_registry(entries)
        assert reg.tier_ladder == []
        assert reg.candidate_tiers_below("some-model") == []
        assert reg.frontier_model() is None
        assert reg.judge_model() == "tier-mid"  # ultimate default, gateway-alias contract

    def test_malformed_entries_ignored(self):
        reg = build_registry([{}, {"model_name": None}, {"model_name": "x", "model_info": "bad"}, "junk"])
        assert reg.tier_ladder == []
        assert reg.pricing == {}


class TestGetRegistry:
    async def test_static_fallback_on_fetch_failure(self, monkeypatch):
        monkeypatch.setenv("AEP_MODEL_REGISTRY_ENABLED", "true")
        monkeypatch.setenv("LITELLM_URL", "http://gateway.invalid:4000")
        _model_registry.invalidate_cache()
        with patch.object(_model_registry.httpx, "AsyncClient") as client_cls:
            client = AsyncMock()
            client.get = AsyncMock(side_effect=RuntimeError("gateway down"))
            client_cls.return_value.__aenter__ = AsyncMock(return_value=client)
            client_cls.return_value.__aexit__ = AsyncMock(return_value=None)
            reg = await get_registry()
        assert reg.source == "static"
        # static fallback == the legacy hardcoded behavior
        assert reg.tier_of("gpt-5.6-sol") == "tier-high"
        assert reg.candidate_tiers_below("azure/gpt-5.6-sol") == ["tier-low", "tier-mid"]
        _model_registry.invalidate_cache()

    async def test_gateway_payload_parsed(self, monkeypatch):
        monkeypatch.setenv("AEP_MODEL_REGISTRY_ENABLED", "true")
        _model_registry.invalidate_cache()
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json = MagicMock(return_value={"data": CLAUDE_ENTRIES})
        with patch.object(_model_registry.httpx, "AsyncClient") as client_cls:
            client = AsyncMock()
            client.get = AsyncMock(return_value=resp)
            client_cls.return_value.__aenter__ = AsyncMock(return_value=client)
            client_cls.return_value.__aexit__ = AsyncMock(return_value=None)
            reg = await get_registry()
            cached = await get_registry()  # second call served from TTL cache
        assert reg.source == "gateway"
        assert reg.frontier_model() == "claude-opus-9"
        assert cached is reg
        assert client.get.await_count == 1
        _model_registry.invalidate_cache()

    async def test_kill_switch_serves_static(self, monkeypatch):
        monkeypatch.setenv("AEP_MODEL_REGISTRY_ENABLED", "false")
        _model_registry.invalidate_cache()
        reg = await get_registry()
        assert reg.source == "static"
        _model_registry.invalidate_cache()
