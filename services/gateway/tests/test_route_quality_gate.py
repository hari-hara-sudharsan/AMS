"""Unit tests for AEPQualityRouter pre-call hook."""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routers.route_quality_gate import AEPQualityRouter


def _make_data(route_mode: str = "quality") -> dict:
    return {
        "model": "tier-auto",
        "metadata": {"route_mode": route_mode},
        "messages": [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Design a distributed billing system."},
        ],
    }


@pytest.mark.asyncio
async def test_quality_router_skips_in_monitor_mode(monkeypatch):
    """MONITOR-only mode never pays classifier latency even when route_mode=quality."""
    monkeypatch.setenv("AEP_MODE", "monitor")
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.99)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result == data
    classifier.score.assert_not_called()


@pytest.mark.asyncio
async def test_quality_router_skips_non_completion_calls():
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.99)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()

    result = await logger.async_pre_call_hook(None, None, data, call_type="embedding")

    assert result == data
    classifier.score.assert_not_called()


@pytest.mark.asyncio
async def test_quality_router_skips_non_quality_mode():
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.99)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data(route_mode="load")

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result == data
    classifier.score.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("score", "expected_tier"),
    [(0.9, "tier-high"), (0.5, "tier-mid"), (0.1, "tier-low")],
)
async def test_quality_router_maps_scores_to_tiers(score: float, expected_tier: str):
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=score)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result["model"] == expected_tier
    assert result["metadata"]["ae_route_mode"] == "quality"
    assert result["metadata"]["ae_routed_model"] == expected_tier
    assert result["metadata"]["ae_router_score"] == round(score, 4)
    assert result["metadata"]["ae_original_model"] == "tier-auto"


@pytest.mark.asyncio
async def test_quality_router_fails_open_on_classifier_error():
    classifier = MagicMock()
    classifier.score = AsyncMock(side_effect=TimeoutError("classifier timed out"))
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result == data
    assert result["model"] == "tier-auto"
    assert "ae_routed_model" not in result["metadata"]
    # Fail-open still keeps the tier-auto origin stamp so economics can count
    # the request in /metrics/tier-auto-distribution (as a fallback-routed call).
    assert result["metadata"]["ae_route_origin"] == "tier-auto"


@pytest.mark.parametrize(
    ("score", "expected_tier"),
    [(0.9, "tier-high"), (0.5, "tier-mid"), (0.1, "tier-low")],
)
async def test_tier_auto_routes_by_quality_without_route_mode(
    score: float, expected_tier: str
):
    """model=tier-auto quality-routes by DEFAULT (no route_mode needed)."""
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=score)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()
    del data["metadata"]["route_mode"]

    result = await logger.async_pre_call_hook(None, None, data, call_type="acompletion")

    assert result["model"] == expected_tier
    assert result["metadata"]["ae_route_mode"] == "quality"
    assert result["metadata"]["ae_routed_model"] == expected_tier
    assert result["metadata"]["ae_original_model"] == "tier-auto"
    assert result["metadata"]["ae_route_origin"] == "tier-auto"


async def test_tier_auto_routes_without_metadata_key():
    """tier-auto with NO metadata dict at all still quality-routes."""
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.9)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()
    del data["metadata"]

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result["model"] == "tier-high"
    assert result["metadata"]["ae_route_origin"] == "tier-auto"


@pytest.mark.parametrize("opt_out_mode", ["load", "pinned"])
async def test_tier_auto_opt_out_modes_skip_quality_routing(opt_out_mode: str):
    """Explicit route_mode=load/pinned on tier-auto opts out of quality routing
    but keeps the origin stamp for analytics."""
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.99)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data(route_mode=opt_out_mode)

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result["model"] == "tier-auto"
    classifier.score.assert_not_called()
    assert result["metadata"]["ae_route_origin"] == "tier-auto"
    assert "ae_routed_model" not in result["metadata"]


async def test_explicit_quality_on_pinned_model_stamps_explicit_origin():
    """route_mode=quality on a non-tier-auto model routes and is marked explicit."""
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.9)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data(route_mode="quality")
    data["model"] = "tier-mid"

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result["model"] == "tier-high"
    assert result["metadata"]["ae_route_origin"] == "explicit"
    assert result["metadata"]["ae_original_model"] == "tier-mid"


async def test_non_tier_auto_without_quality_mode_untouched():
    """A pinned model without route_mode=quality is never stamped or routed."""
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.9)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data(route_mode="load")
    data["model"] = "tier-low"

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result["model"] == "tier-low"
    classifier.score.assert_not_called()
    assert "ae_route_origin" not in result["metadata"]


async def test_tier_auto_monitor_mode_leaves_data_untouched(monkeypatch):
    """AEP_MODE=monitor disables even tier-auto routing and stamping."""
    monkeypatch.setenv("AEP_MODE", "monitor")
    classifier = MagicMock()
    classifier.score = AsyncMock(return_value=0.9)
    logger = AEPQualityRouter(classifier=classifier)
    data = _make_data()
    del data["metadata"]["route_mode"]

    result = await logger.async_pre_call_hook(None, None, data, call_type="completion")

    assert result["model"] == "tier-auto"
    classifier.score.assert_not_called()
    assert "ae_route_origin" not in result["metadata"]
