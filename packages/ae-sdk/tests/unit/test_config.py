"""Tests for ae._config and ae.init() (SDK-01, SDK-04)."""

import os
import pytest
from ae._config import AEPConfig, GuardrailConfig, get_config, set_config


def test_aepconfig_required_fields():
    """AEPConfig accepts all SDK-01 init() parameters."""
    config = AEPConfig(
        project="my-project",
        env="prod",
        api_key="sk-virtual-key-001",
        gateway_url="http://litellm-proxy:4000",
        langfuse_public_key="pk-lf-xxx",
        langfuse_secret_key="sk-lf-xxx",
        langfuse_host="https://cloud.langfuse.com",
        default_tags={"team": "billing"},
    )
    assert config.project == "my-project"
    assert config.env == "prod"
    assert config.gateway_url == "http://litellm-proxy:4000"
    assert config.default_tags == {"team": "billing"}


def test_guardrail_config_defaults():
    """GuardrailConfig has safe defaults."""
    g = GuardrailConfig()
    assert g.on_breach == "abort"
    assert g.max_iterations is None
    assert g.max_cost_usd is None


def test_set_and_get_config(sample_aep_config):
    """set_config/get_config round-trips the AEPConfig."""
    set_config(sample_aep_config)
    retrieved = get_config()
    assert retrieved is not None
    assert retrieved.project == "test-project"


def test_init_sets_openai_base_url():
    """ae.init() sets OPENAI_BASE_URL to gateway_url (SDK-04, D-06)."""
    import ae
    ae.init(
        project="test",
        env="test",
        api_key="sk-test",
        gateway_url="http://litellm-proxy:4000",
    )
    assert os.environ.get("OPENAI_BASE_URL") == "http://litellm-proxy:4000"


def test_init_sets_openai_api_key():
    """ae.init() sets OPENAI_API_KEY to the provided api_key (D-06)."""
    import ae
    ae.init(project="test", env="test", api_key="sk-virtual-key-999", gateway_url="http://x:4000")
    assert os.environ.get("OPENAI_API_KEY") == "sk-virtual-key-999"


def test_init_stores_config_retrievable():
    """After ae.init(), get_config() returns the AEPConfig (SDK-01)."""
    import ae
    from ae._config import get_config
    ae.init(project="stored-proj", env="staging", api_key="sk-abc", gateway_url="http://gw:4000")
    cfg = get_config()
    assert cfg is not None
    assert cfg.project == "stored-proj"
    assert cfg.env == "staging"


def test_init_sets_langfuse_public_key():
    """ae.init() sets LANGFUSE_PUBLIC_KEY env var when provided (GW-03)."""
    import ae
    ae.init(
        project="p", env="test", api_key="sk-k",
        gateway_url="http://x:4000",
        langfuse_public_key="pk-lf-mykey",
    )
    assert os.environ.get("LANGFUSE_PUBLIC_KEY") == "pk-lf-mykey"


def test_init_sets_langfuse_secret_key():
    """ae.init() sets LANGFUSE_SECRET_KEY env var when provided (GW-03)."""
    import ae
    ae.init(
        project="p", env="test", api_key="sk-k",
        gateway_url="http://x:4000",
        langfuse_secret_key="sk-lf-mykey",
    )
    assert os.environ.get("LANGFUSE_SECRET_KEY") == "sk-lf-mykey"


def test_init_sets_langfuse_host():
    """ae.init() sets LANGFUSE_HOST env var (defaults to cloud.langfuse.com)."""
    import ae
    ae.init(project="p", env="test", api_key="sk-k", gateway_url="http://x:4000")
    assert os.environ.get("LANGFUSE_HOST") == "https://cloud.langfuse.com"


def test_init_second_call_overwrites():
    """Second ae.init() call overwrites first (OPENAI_BASE_URL updated)."""
    import ae
    ae.init(project="p1", env="test", api_key="sk-1", gateway_url="http://gw1:4000")
    ae.init(project="p2", env="test", api_key="sk-2", gateway_url="http://gw2:4000")
    assert os.environ.get("OPENAI_BASE_URL") == "http://gw2:4000"
    from ae._config import get_config
    assert get_config().project == "p2"


def test_init_no_langfuse_keys_does_not_set_public_key():
    """ae.init() with no langfuse keys does NOT set LANGFUSE_PUBLIC_KEY env var."""
    import ae
    # Clear the env var if previously set
    os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
    ae.init(project="p", env="test", api_key="sk-k", gateway_url="http://x:4000")
    assert os.environ.get("LANGFUSE_PUBLIC_KEY") is None
