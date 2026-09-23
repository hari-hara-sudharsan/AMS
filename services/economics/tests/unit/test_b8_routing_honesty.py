"""Regression test for B8: routing-distribution must not fabricate savings/coverage.

Previously, with no real token counts, tokens were back-derived from cost
(tokens = cost / frontier_price), making the frontier counterfactual equal to
the actual cost by construction → cost_savings_usd was ALWAYS $0. And missing
routing decisions defaulted to "tier-frontier" and were counted, so
router_coverage_pct always read 100%. Both are dishonest.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest


@pytest.mark.asyncio
class TestB8RoutingHonesty:
    def _window(self):
        now = datetime.now(timezone.utc)
        return (now - timedelta(days=1)).isoformat(), now.isoformat()

    async def test_no_token_basis_yields_null_savings_not_zero(self, test_client, mock_langfuse):
        from_ts, to_ts = self._window()
        traces = [
            MagicMock(id="t1", total_cost=0.01, total_tokens=0, output={"generation": {}}),
            MagicMock(id="t2", total_cost=0.02, total_tokens=None, output={"generation": {}}),
        ]
        result = MagicMock(); result.data = traces; result.meta = MagicMock(total_pages=1)
        mock_langfuse.trace.list = AsyncMock(return_value=result)

        r = test_client.get("/metrics/routing-distribution",
                            params={"project": "p", "from": from_ts, "to": to_ts})
        assert r.status_code == 200
        d = r.json()
        # No token basis → savings must be null (unknown), NOT a fabricated $0.
        assert d["cost_savings_usd"] is None, d
        assert d["cost_savings_pct"] is None
        assert d["total_cost_if_frontier_usd"] is None
        # No real routing decisions → coverage is 0%, not a fabricated 100%.
        assert d["router_coverage_pct"] == 0.0

    async def test_real_tokens_and_decisions_yield_grounded_savings(self, test_client, mock_langfuse):
        from_ts, to_ts = self._window()
        traces = [
            MagicMock(id="t1", total_cost=0.0003, total_tokens=100,
                      output={"generation": {"ae_routed_model": "tier-mid", "ae_router_confidence": 0.9}}),
        ]
        result = MagicMock(); result.data = traces; result.meta = MagicMock(total_pages=1)
        mock_langfuse.trace.list = AsyncMock(return_value=result)

        r = test_client.get("/metrics/routing-distribution",
                            params={"project": "p", "from": from_ts, "to": to_ts})
        assert r.status_code == 200
        d = r.json()
        assert d["cost_savings_usd"] is not None
        assert d["router_coverage_pct"] == 100.0
