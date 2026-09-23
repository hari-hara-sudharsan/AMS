"""Unit tests for the RETIRED smart_routing sentinel in AEPModelOverrideLogger (hook 3).

The sentinel ``route:quality`` was written by the retired smart_routing lever
(ADR-0009; rule disabled 2026-07-10). A stale sentinel row must be a guarded
NO-OP: never pinned as a literal model name, and no longer opting the request
into quality routing. Quality routing itself (hook 5: tier-auto default +
explicit route_mode=quality) is unaffected. Concrete override models keep the
existing rewrite behavior.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from hooks import cache_control_hook as cc


@pytest.fixture(autouse=True)
def _clean_state():
    cc._feature_model_override.clear()
    orig_loaded = cc._state["startup_loaded"]
    cc._state["startup_loaded"] = True  # skip Postgres load in the hook
    yield
    cc._feature_model_override.clear()
    cc._state["startup_loaded"] = orig_loaded


def _data(project="proj1", feature="featA", model="tier-high", metadata_extra=None):
    metadata = {"tags": {"ae.project": project, "ae.feature": feature}}
    if metadata_extra:
        metadata.update(metadata_extra)
    return {"model": model, "messages": [{"role": "user", "content": "hi"}], "metadata": metadata}


async def test_quality_sentinel_is_retired_noop():
    """Stale route:quality rows: no model pin AND no quality opt-in (lever retired)."""
    cc._feature_model_override["proj1:featA"] = cc._ROUTE_QUALITY_SENTINEL
    data = _data()
    out = await cc.aep_model_override_logger.async_pre_call_hook(None, None, data, "completion")
    assert out["model"] == "tier-high"  # never pinned to the sentinel
    assert "route_mode" not in out["metadata"]


async def test_override_hook_handles_list_form_tags():
    """SDK sends tags as a list of 'k:v' strings — hook 3 must parse them."""
    cc._feature_model_override["proj1:featA"] = "tier-low"
    data = _data()
    data["metadata"]["tags"] = ["ae.project:proj1", "ae.feature:featA"]
    out = await cc.aep_model_override_logger.async_pre_call_hook(None, None, data, "acompletion")
    assert out["model"] == "tier-low"


async def test_concrete_override_still_rewrites_model():
    cc._feature_model_override["proj1:featA"] = "tier-low"
    data = _data()
    out = await cc.aep_model_override_logger.async_pre_call_hook(None, None, data, "completion")
    assert out["model"] == "tier-low"
    assert "route_mode" not in out["metadata"]


async def test_no_override_is_noop():
    data = _data()
    out = await cc.aep_model_override_logger.async_pre_call_hook(None, None, data, "completion")
    assert out["model"] == "tier-high"
    assert "route_mode" not in out["metadata"]


async def test_sentinel_ignored_for_non_completion():
    cc._feature_model_override["proj1:featA"] = cc._ROUTE_QUALITY_SENTINEL
    data = _data()
    out = await cc.aep_model_override_logger.async_pre_call_hook(None, None, data, "embedding")
    assert "route_mode" not in out["metadata"]
