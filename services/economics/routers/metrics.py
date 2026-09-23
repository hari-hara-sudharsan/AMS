"""Aggregator for the /metrics surface.

This module used to hold all 40 endpoints in ~3,500 lines. ADR-0010 Phase 2 split
them into feature-first domain packages; this file now only mounts them, so the
URL surface and the ``/metrics`` prefix stay in exactly one place.

  agent_roi     4 endpoints
  ingestion     9 endpoints
  overview      2 endpoints
  usage         5 endpoints
  cost          7 endpoints
  tail_risk     4 endpoints
  compliance    5 endpoints
  attribution   4 endpoints

Domain routers are declared without a prefix and mounted here, so every path is
unchanged. Ordering note: ``/agent-roi/{agent_name}`` is parameterized and must
stay declared after its literal siblings (``/refresh``, ``/refresh-status``) —
that ordering is preserved inside domains/agent_roi/router.py.

Query params shared by all metric endpoints:
  project (str, required)
  feature (str, optional) -- omit to aggregate across all features
  from    (ISO 8601 datetime string, required) -- aliased: Python "from_ts"
  to      (ISO 8601 datetime string, required) -- aliased: Python "to_ts"

Note: "from" is a Python reserved keyword; use Query(alias="from") to accept
?from=... from callers while binding to variable "from_ts" in handler.
"""
from __future__ import annotations

from fastapi import APIRouter

from domains.agent_roi.router import router as agent_roi_router
from domains.attribution.router import router as attribution_router
from domains.compliance.router import router as compliance_router
from domains.cost.router import router as cost_router
from domains.ingestion.router import router as ingestion_router
from domains.overview.router import router as overview_router
from domains.tail_risk.router import router as tail_risk_router
from domains.usage.router import router as usage_router

router = APIRouter(prefix="/metrics", tags=["metrics"])

router.include_router(agent_roi_router)
router.include_router(ingestion_router)
router.include_router(overview_router)
router.include_router(usage_router)
router.include_router(cost_router)
router.include_router(tail_risk_router)
router.include_router(compliance_router)
router.include_router(attribution_router)
