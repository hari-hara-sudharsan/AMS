"""Regression: cache_control_hook state must be a singleton across import names.

In the deployed image the same file is importable under TWO module names:
  * "hooks.cache_control_hook"          — LiteLLM config callbacks
    (/app/gateway on sys.path)
  * "gateway.hooks.cache_control_hook"  — LITELLM_WORKER_STARTUP_HOOKS
    (PYTHONPATH=/app)

Without the sys.modules alias guard at the top of the module, Python executes
the file twice and creates two separate copies of the in-memory state dicts.
Control-Plane /internal/*/update pushes then land in one copy while the
pre-call hooks read the other, so every cost lever (semantic cache, model
override, compression) silently no-ops. Root-caused in production 2026-07-11.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

GATEWAY_DIR = Path(__file__).resolve().parents[1]     # .../services/gateway
SERVICES_DIR = GATEWAY_DIR.parent                     # .../services


def test_both_import_names_share_state(monkeypatch):
    # Simulate the container layout: /app/gateway on sys.path (config dir)
    # AND the parent importable as a package root ("gateway.hooks....").
    monkeypatch.syspath_prepend(str(SERVICES_DIR))
    monkeypatch.syspath_prepend(str(GATEWAY_DIR))

    # "gateway" package in the image == services/gateway dir. Provide a parent
    # package alias so "gateway.hooks.cache_control_hook" resolves here too.
    for name in list(sys.modules):
        if "cache_control_hook" in name:
            del sys.modules[name]

    short = importlib.import_module("hooks.cache_control_hook")

    # The alias guard must have pre-registered the long name.
    assert "gateway.hooks.cache_control_hook" in sys.modules
    long = sys.modules["gateway.hooks.cache_control_hook"]

    assert long is short
    assert long._feature_model_override is short._feature_model_override
    assert long._feature_cache_config is short._feature_cache_config
    assert long._feature_compression_config is short._feature_compression_config

    # Writes through one name must be visible through the other.
    short._feature_model_override["proj:feat"] = "gpt-5.6-luna"
    try:
        assert long._feature_model_override.get("proj:feat") == "gpt-5.6-luna"
    finally:
        short._feature_model_override.pop("proj:feat", None)


def test_reverse_import_order_shares_state(monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICES_DIR))
    monkeypatch.syspath_prepend(str(GATEWAY_DIR))

    for name in list(sys.modules):
        if "cache_control_hook" in name:
            del sys.modules[name]

    # Import under the LONG name first (worker-startup-hook order). The image
    # has no gateway/__init__.py needed: "gateway" == services/gateway via
    # namespace package on SERVICES_DIR... locally the dir is named "gateway".
    long = importlib.import_module("gateway.hooks.cache_control_hook")

    assert "hooks.cache_control_hook" in sys.modules
    short = sys.modules["hooks.cache_control_hook"]

    assert short is long
    assert short._feature_cache_config is long._feature_cache_config


def test_loader_copies_share_state_without_sys_modules(monkeypatch):
    """Simulate LiteLLM get_instance_fn: spec_from_file_location + exec_module
    WITHOUT sys.modules registration. Two such loads must still share ALL
    mutable state (dicts anchored on the sys module), or CP pushes land in one
    copy while the hook chain reads another (prod incident 2026-07-12)."""
    import importlib.util

    hook_file = GATEWAY_DIR / "hooks" / "cache_control_hook.py"

    def _load_copy(name):
        spec = importlib.util.spec_from_file_location(name, str(hook_file))
        mod = importlib.util.module_from_spec(spec)
        # Deliberately NOT registering in sys.modules - mirrors LiteLLM.
        spec.loader.exec_module(mod)
        return mod

    a = _load_copy("hooks.cache_control_hook")
    b = _load_copy("copyB.cache_control_hook")

    assert a is not b  # genuinely two module objects...
    # ...but state is shared by identity via the sys anchor:
    assert a._feature_model_override is b._feature_model_override
    assert a._feature_cache_config is b._feature_cache_config
    assert a._feature_compression_config is b._feature_compression_config

    a._feature_model_override["p:f"] = "gpt-5.6-luna"
    try:
        assert b._feature_model_override.get("p:f") == "gpt-5.6-luna"
    finally:
        a._feature_model_override.pop("p:f", None)

    # seed_fn registered through one copy must be visible in the other
    marker = object()
    a.register_seed_fn(marker)
    assert b._state["seed_fn"] is marker
    b.register_seed_fn(None)
