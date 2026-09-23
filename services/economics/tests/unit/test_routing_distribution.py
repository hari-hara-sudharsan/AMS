"""Unit tests for GET /metrics/routing-distribution endpoint.

Tests routing metrics extraction, cost savings calculation, and coverage tracking.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest


@pytest.mark.asyncio
class TestRoutingDistributionEndpoint:
    """Test routing distribution metrics endpoint."""

    async def test_routing_distribution_basic(self, test_client, mock_langfuse):
        """GET /metrics/routing-distribution returns routing decision breakdown."""
        now = datetime.now(timezone.utc)
        from_ts = (now - timedelta(days=1)).isoformat()
        to_ts = now.isoformat()

        # Mock trace list response with routing data
        mock_traces = [
            MagicMock(
                id="trace-1",
                total_cost=0.001,
                total_tokens=100,
                output={
                    "generation": {
                        "ae_routed_model": "tier-mid",
                        "ae_router_confidence": 0.92,
                    }
                },
            ),
            MagicMock(
                id="trace-2",
                total_cost=0.002,
                total_tokens=200,
                output={
                    "generation": {
                        "ae_routed_model": "tier-frontier",
                        "ae_router_confidence": 0.55,
                    }
                },
            ),
            MagicMock(
                id="trace-3",
                total_cost=0.0005,
                total_tokens=50,
                output={
                    "generation": {
                        "ae_routed_model": "tier-mid",
                        "ae_router_confidence": 0.88,
                    }
                },
            ),
        ]

        mock_result = MagicMock()
        mock_result.data = mock_traces
        mock_result.meta = MagicMock(total_pages=1)

        # Setup mock_langfuse
        mock_langfuse.trace.list = AsyncMock(return_value=mock_result)

        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": from_ts,
                "to": to_ts,
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert data["project"] == "test-project"
        assert data["total_calls"] == 3
        assert data["router_coverage_pct"] == 100.0  # All have routing data
        assert "routing_distribution" in data
        assert len(data["routing_distribution"]) == 2  # tier-mid and tier-frontier

    async def test_routing_distribution_missing_routing_data(
        self, test_client, mock_langfuse
    ):
        """Traces without routing data default to tier-frontier."""
        now = datetime.now(timezone.utc)
        from_ts = (now - timedelta(days=1)).isoformat()
        to_ts = now.isoformat()

        # Mock trace with missing ae_routed_model
        mock_traces = [
            MagicMock(
                id="trace-1",
                total_cost=0.001,
                total_tokens=100,
                output={"generation": {}},  # No routing data
            ),
        ]

        mock_result = MagicMock()
        mock_result.data = mock_traces
        mock_result.meta = MagicMock(total_pages=1)

        mock_langfuse.trace.list = AsyncMock(return_value=mock_result)

        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": from_ts,
                "to": to_ts,
            },
        )

        assert response.status_code == 200
        data = response.json()

        # Should default to tier-frontier
        assert any(
            item["routed_to"] == "tier-frontier"
            for item in data["routing_distribution"]
        )

    async def test_routing_distribution_cost_savings(self, test_client, mock_langfuse):
        """Cost savings calculation is correct (counterfactual vs frontier)."""
        now = datetime.now(timezone.utc)
        from_ts = (now - timedelta(days=1)).isoformat()
        to_ts = now.isoformat()

        # Mock: 1 frontier call, 2 mid calls (all 100 tokens)
        # Blended tier prices: frontier $0.010/1K (gpt-5.6-sol), mid $0.00625/1K (gpt-5.6-terra)
        # Counterfactual (all frontier): 300 tokens * $0.010/1K = $0.0030
        # Actual total_cost (from traces): $0.0015 + $0.0003 + $0.0003 = $0.0021
        # Savings: $0.0030 - $0.0021 = $0.0009 (>= 0)
        mock_traces = [
            MagicMock(
                id="trace-1",
                total_cost=0.0015,
                total_tokens=100,
                output={
                    "generation": {
                        "ae_routed_model": "tier-frontier",
                        "ae_router_confidence": 0.5,
                    }
                },
            ),
            MagicMock(
                id="trace-2",
                total_cost=0.0003,
                total_tokens=100,
                output={
                    "generation": {
                        "ae_routed_model": "tier-mid",
                        "ae_router_confidence": 0.9,
                    }
                },
            ),
            MagicMock(
                id="trace-3",
                total_cost=0.0003,
                total_tokens=100,
                output={
                    "generation": {
                        "ae_routed_model": "tier-mid",
                        "ae_router_confidence": 0.9,
                    }
                },
            ),
        ]

        mock_result = MagicMock()
        mock_result.data = mock_traces
        mock_result.meta = MagicMock(total_pages=1)

        mock_langfuse.trace.list = AsyncMock(return_value=mock_result)

        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": from_ts,
                "to": to_ts,
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert data["total_calls"] == 3
        assert data["cost_savings_usd"] >= 0  # Should be positive
        assert data["cost_savings_pct"] >= 0  # Should be positive percentage

    async def test_routing_distribution_empty_traces(self, test_client, mock_langfuse):
        """Empty trace list returns zero metrics gracefully."""
        now = datetime.now(timezone.utc)
        from_ts = (now - timedelta(days=1)).isoformat()
        to_ts = now.isoformat()

        mock_result = MagicMock()
        mock_result.data = []
        mock_result.meta = MagicMock(total_pages=1)

        mock_langfuse.trace.list = AsyncMock(return_value=mock_result)

        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": from_ts,
                "to": to_ts,
            },
        )

        assert response.status_code == 200
        data = response.json()

        assert data["total_calls"] == 0
        assert data["router_coverage_pct"] == 0.0
        # B8: with no traces there is no token basis, so savings is null (unknown),
        # not a fabricated $0 that reads like "no opportunity".
        assert data["cost_savings_usd"] is None

    async def test_routing_distribution_invalid_timestamp(self, test_client):
        """Invalid ISO 8601 timestamp returns 422 error."""
        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": "not-a-timestamp",
                "to": "also-invalid",
            },
        )

        assert response.status_code == 422

    async def test_routing_distribution_with_feature_filter(
        self, test_client, mock_langfuse
    ):
        """Feature parameter filters traces by ae.feature tag."""
        now = datetime.now(timezone.utc)
        from_ts = (now - timedelta(days=1)).isoformat()
        to_ts = now.isoformat()

        mock_traces = [
            MagicMock(
                id="trace-1",
                total_cost=0.001,
                total_tokens=100,
                output={
                    "generation": {
                        "ae_routed_model": "tier-mid",
                        "ae_router_confidence": 0.92,
                    }
                },
            ),
        ]

        mock_result = MagicMock()
        mock_result.data = mock_traces
        mock_result.meta = MagicMock(total_pages=1)

        mock_langfuse.trace.list = AsyncMock(return_value=mock_result)

        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "feature": "search",
                "from": from_ts,
                "to": to_ts,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["feature"] == "search"


@pytest.mark.asyncio
class TestRoutingDistributionReadModel:
    """The endpoint must prefer the uncapped read model (finding 16b).

    The Langfuse tests above still pass because there is no DB in unit tests, so
    read_model_usage.routing_distribution() returns None and the endpoint falls
    back — which is the intended contract. These tests cover the other branch.
    """

    async def test_read_model_is_preferred_over_langfuse(self, test_client, mock_langfuse, monkeypatch):
        import read_model_usage

        async def _fake(project, feature, from_dt, to_dt):
            return {
                "routing_distribution": [
                    {"routed_to": "tier-low", "call_count": 3, "cost_saved_usd": 0.5,
                     "confidence_avg": 0.4, "pct_calls": 75.0},
                    {"routed_to": "tier-mid", "call_count": 1, "cost_saved_usd": 0.1,
                     "confidence_avg": 0.8, "pct_calls": 25.0},
                ],
                "total_calls": 4,
                "total_cost_actual_usd": 0.02,
                "total_cost_if_frontier_usd": 0.62,
                "cost_savings_usd": 0.6,
                "cost_savings_pct": 96.8,
                "router_coverage_pct": 100.0,
                "note": None,
            }

        monkeypatch.setattr(read_model_usage, "routing_distribution", _fake)
        mock_langfuse.trace.list = AsyncMock(
            side_effect=AssertionError("Langfuse must not be queried when the read model answers")
        )

        now = datetime.now(timezone.utc)
        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": (now - timedelta(days=1)).isoformat(),
                "to": now.isoformat(),
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total_calls"] == 4
        assert data["router_coverage_pct"] == 100.0
        # The read model has no scan ceiling, so this must never be True.
        assert data["truncated"] is False
        assert [d["routed_to"] for d in data["routing_distribution"]] == ["tier-low", "tier-mid"]

    async def test_falls_back_to_langfuse_when_read_model_unavailable(self, test_client, mock_langfuse, monkeypatch):
        """None (no engine / ECONOMICS_METRICS_SOURCE=langfuse) must fall through."""
        import read_model_usage

        async def _none(project, feature, from_dt, to_dt):
            return None

        monkeypatch.setattr(read_model_usage, "routing_distribution", _none)

        mock_result = MagicMock()
        mock_result.data = []
        mock_result.meta = MagicMock(total_pages=1)
        mock_langfuse.trace.list = AsyncMock(return_value=mock_result)

        now = datetime.now(timezone.utc)
        response = test_client.get(
            "/metrics/routing-distribution",
            params={
                "project": "test-project",
                "from": (now - timedelta(days=1)).isoformat(),
                "to": now.isoformat(),
            },
        )

        assert response.status_code == 200
        mock_langfuse.trace.list.assert_awaited()
