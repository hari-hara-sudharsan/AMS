"""Tests for services/gateway/proxy_config.yaml: semantic cache and callback settings (GW-01-GW-04, MT-03)."""

import pytest
import yaml
from pathlib import Path

# Repo root is four levels up: packages/ae-sdk/tests/unit/this_file.py
_REPO_ROOT = Path(__file__).resolve().parents[4]
_PROXY_CONFIG_PATH = _REPO_ROOT / "services" / "gateway" / "proxy_config.yaml"
_OPA_DATA_PATH = _REPO_ROOT / "deploy" / "opa" / "data" / "aep.json"


@pytest.fixture
def proxy_config():
    """Load services/gateway/proxy_config.yaml as a dict."""
    path = _PROXY_CONFIG_PATH
    assert path.exists(), f"{path} must exist (create it in Plan 04)"
    with open(path) as f:
        return yaml.safe_load(f)


def test_three_tier_model_list(proxy_config):
    """proxy_config.yaml has high/mid/low tier aliases in model_list (GW-01, D-07)."""
    model_names = [m["model_name"] for m in proxy_config.get("model_list", [])]
    assert "tier-high" in model_names, f"Missing tier-high in {model_names}"
    assert "tier-mid" in model_names, f"Missing tier-mid in {model_names}"
    assert "tier-low" in model_names, f"Missing tier-low in {model_names}"


def test_opa_default_allowlist_matches_gateway_tiers(proxy_config):
    """OPA default allowlist must include the public gateway tier aliases."""
    with open(_OPA_DATA_PATH) as f:
        opa_data = yaml.safe_load(f)

    model_names = {m["model_name"] for m in proxy_config.get("model_list", [])}
    allowlist = set(opa_data["aep"]["limits"]["default"]["model_allowlist"])

    for tier in ("tier-high", "tier-mid", "tier-low", "tier-auto"):
        assert tier in model_names, f"Missing {tier} in gateway proxy_config.yaml"
        assert tier in allowlist, f"Missing {tier} in OPA default model_allowlist"


def test_routing_strategy(proxy_config):
    """proxy_config.yaml uses usage-based-routing-v2 (GW-01)."""
    router = proxy_config.get("router_settings", {})
    assert router.get("routing_strategy") == "usage-based-routing-v2"


def test_num_retries(proxy_config):
    """proxy_config.yaml has num_retries: 2 (GW-01)."""
    router = proxy_config.get("router_settings", {})
    assert router.get("num_retries") == 2


def test_langfuse_callback_not_otel(proxy_config):
    """success_callback is disabled or plain 'langfuse', never 'langfuse_otel'."""
    settings = proxy_config.get("litellm_settings", {})
    callbacks = settings.get("success_callback", [])
    assert "langfuse_otel" not in callbacks, "'langfuse_otel' must NOT be used (see Pitfall 7)"
    assert callbacks == [] or "langfuse" in callbacks


def test_failure_callback_langfuse(proxy_config):
    """failure_callback is disabled or uses plain 'langfuse' for error traces."""
    settings = proxy_config.get("litellm_settings", {})
    callbacks = settings.get("failure_callback", [])
    assert "langfuse_otel" not in callbacks
    assert callbacks == [] or "langfuse" in callbacks


def test_semantic_cache_configured(proxy_config):
    """proxy_config.yaml has similarity_threshold >= 0.92 (GW-04)."""
    def find_threshold(d):
        if isinstance(d, dict):
            for k, v in d.items():
                if k == "similarity_threshold":
                    return v
                result = find_threshold(v)
                if result is not None:
                    return result
        elif isinstance(d, list):
            for item in d:
                result = find_threshold(item)
                if result is not None:
                    return result
        return None
    threshold = find_threshold(proxy_config)
    assert threshold is not None, "similarity_threshold not found in proxy_config.yaml"
    assert float(threshold) >= 0.92, f"similarity_threshold {threshold} < 0.92"


def test_master_key_from_env(proxy_config):
    """general_settings.master_key uses env var reference (GW-02, MT-02)."""
    general = proxy_config.get("general_settings", {})
    assert general.get("master_key") == "os.environ/LITELLM_MASTER_KEY"


def test_database_url_from_env(proxy_config):
    """general_settings.database_url uses env var reference (GW-02)."""
    general = proxy_config.get("general_settings", {})
    assert general.get("database_url") == "os.environ/DATABASE_URL"


def test_pii_suppression_in_settings(proxy_config):
    """litellm_settings has drop_params: true to suppress raw content (MT-03)."""
    settings = proxy_config.get("litellm_settings", {})
    # drop_params removes provider-specific params that could contain PII
    assert settings.get("drop_params") is True
