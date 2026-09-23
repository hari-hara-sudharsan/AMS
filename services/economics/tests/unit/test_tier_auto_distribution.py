"""Unit tests for GET /metrics/tier-auto-distribution.

Only traces stamped ae_route_origin="tier-auto" (written by gateway hook 5,
AEPQualityRouter) count. Quality-routed traces carry ae_routed_model /
ae_router_score; fallback traces (classifier fail-open or route_mode opt-out)
are attributed via the ae.model trace tag when possible, else "fallback".
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest


def _window() -> dict:
    now = datetime.now(timezone.utc)
    return {
        "project": "test-project",
        "from": (now - timedelta(days=1)).isoformat(),
        "to": now.isoformat(),
    }


def _mock_trace(metadata: dict, tags: list[str] | None = None) -> MagicMock:
    return MagicMock(
        id=f"trace-{id(metadata)}",
        total_cost=0.001,
        total_tokens=100,
        output=None,
        metadata=metadata,
        tags=tags or [],
    )


def _set_traces(mock_langfuse, traces: list) -> None:
    result = MagicMock()
    result.data = traces
    result.meta = MagicMock(total_pages=1)
    mock_langfuse.trace.list = AsyncMock(return_value=result)


@pytest.mark.asyncio
class TestTierAutoDistribution:
    async def test_counts_only_tier_auto_stamped_traces(self, test_client, mock_langfuse):
        _set_traces(mock_langfuse, [
            _mock_trace({
                "ae_route_origin": "tier-auto",
                "ae_routed_model": "tier-high",
                "ae_router_score": 0.8,
            }),
            _mock_trace({
                "ae_route_origin": "tier-auto",
                "ae_routed_model": "tier-low",
                "ae_router_score": 0.1,
            }),
            # explicit route_mode=quality on a pinned model -- NOT tier-auto
            _mock_trace({
                "ae_route_origin": "explicit",
                "ae_routed_model": "tier-mid",
                "ae_router_score": 0.5,
            }),
            # unrouted, unstamped trace
            _mock_trace({}),
        ])

        resp = test_client.get("/metrics/tier-auto-distribution", params=_window())

        assert resp.status_code == 200
        data = resp.json()
        assert data["total_tier_auto_calls"] == 2
        assert data["quality_routed_calls"] == 2
        assert data["fallback_calls"] == 0
        tiers = {t["tier"]: t for t in data["tiers"]}
        assert tiers["tier-high"]["call_count"] == 1
        assert tiers["tier-low"]["call_count"] == 1
        assert tiers["tier-high"]["pct_calls"] == 50.0
        assert data["avg_router_score"] == pytest.approx(0.45)

    async def test_reads_routing_breadcrumbs_from_trace_tags(self, test_client, mock_langfuse):
        """Production path: hook 6 promotes routing keys into trace TAGS (request
        metadata does not surface on the Langfuse trace root)."""
        _set_traces(mock_langfuse, [
            _mock_trace({}, tags=[
                "ae.project:test-project",
                "ae.route_origin:tier-auto",
                "ae.routed_model:tier-high",
                "ae.router_score:0.82",
            ]),
            _mock_trace({}, tags=[
                "ae.project:test-project",
                "ae.route_origin:tier-auto",
                "ae.routed_model:tier-low",
                "ae.router_score:0.05",
            ]),
            # tagged trace without tier-auto origin -- excluded
            _mock_trace({}, tags=["ae.project:test-project", "ae.model:gpt-5.6-terra"]),
        ])

        resp = test_client.get("/metrics/tier-auto-distribution", params=_window())

        assert resp.status_code == 200
        data = resp.json()
        assert data["total_tier_auto_calls"] == 2
        assert data["quality_routed_calls"] == 2
        tiers = {t["tier"]: t for t in data["tiers"]}
        assert tiers["tier-high"]["call_count"] == 1
        assert tiers["tier-high"]["avg_router_score"] == pytest.approx(0.82)
        assert data["avg_router_score"] == pytest.approx((0.82 + 0.05) / 2)

    async def test_fallback_tier_derived_from_ae_model_tag(self, test_client, mock_langfuse):
        _set_traces(mock_langfuse, [
            # fail-open tier-auto call resolved by LiteLLM to a concrete model
            _mock_trace(
                {"ae_route_origin": "tier-auto"},
                tags=["ae.project:test-project", "ae.model:gpt-5.6-luna"],
            ),
            # fail-open call where ae.model stayed tier-auto -> generic fallback
            _mock_trace(
                {"ae_route_origin": "tier-auto"},
                tags=["ae.model:tier-auto"],
            ),
        ])

        resp = test_client.get("/metrics/tier-auto-distribution", params=_window())

        assert resp.status_code == 200
        data = resp.json()
        assert data["total_tier_auto_calls"] == 2
        assert data["quality_routed_calls"] == 0
        assert data["fallback_calls"] == 2
        tiers = {t["tier"]: t for t in data["tiers"]}
        assert tiers["tier-low"]["call_count"] == 1  # gpt-5.6-luna -> tier-low
        assert tiers["fallback"]["call_count"] == 1
        assert data["avg_router_score"] is None

    async def test_mixed_routed_and_fallback(self, test_client, mock_langfuse):
        _set_traces(mock_langfuse, [
            _mock_trace({
                "ae_route_origin": "tier-auto",
                "ae_routed_model": "tier-mid",
                "ae_router_score": 0.5,
            }),
            _mock_trace({
                "ae_route_origin": "tier-auto",
                "ae_routed_model": "tier-mid",
                "ae_router_score": 0.4,
            }),
            _mock_trace({"ae_route_origin": "tier-auto"}),
        ])

        resp = test_client.get("/metrics/tier-auto-distribution", params=_window())

        data = resp.json()
        assert data["total_tier_auto_calls"] == 3
        assert data["quality_routed_calls"] == 2
        assert data["fallback_calls"] == 1
        tiers = {t["tier"]: t for t in data["tiers"]}
        assert tiers["tier-mid"]["call_count"] == 2
        assert tiers["tier-mid"]["avg_router_score"] == pytest.approx(0.45)
        assert tiers["tier-mid"]["pct_calls"] == pytest.approx(100.0 * 2 / 3)

    async def test_empty_window_returns_zeroes(self, test_client, mock_langfuse):
        _set_traces(mock_langfuse, [])

        resp = test_client.get("/metrics/tier-auto-distribution", params=_window())

        assert resp.status_code == 200
        data = resp.json()
        assert data["total_tier_auto_calls"] == 0
        assert data["tiers"] == []
        assert data["avg_router_score"] is None
        assert data["truncated"] is False
