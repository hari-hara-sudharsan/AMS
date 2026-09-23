"""Unified multi-agent context and orchestration optimization recommendation.

The underlying detectors intentionally remain independent: sequential-hop growth and
parent-to-child duplication measure different failure modes.  This rule combines any
detected signals into one feature-level recommendation so operators get one coherent
handoff-optimization action item rather than two competing cards.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Optional

import httpx
from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules.multi_agent_context_optimization import evaluate_multi_agent_context_optimization
from rules.multi_agent_orchestration_optimization import evaluate_multi_agent_orchestration_optimization

logger = logging.getLogger(__name__)


async def evaluate_multi_agent_optimization(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    litellm_client: Optional[httpx.AsyncClient] = None,
) -> list[ActionItemCandidate]:
    """Return one recommendation containing all triggered handoff optimization signals."""
    results = await asyncio.gather(
        evaluate_multi_agent_context_optimization(project_id, feature, window_hours, langfuse),
        evaluate_multi_agent_orchestration_optimization(
            project_id, feature, window_hours, langfuse, litellm_client=litellm_client,
        ),
        return_exceptions=True,
    )
    context_candidates, orchestration_candidates = results
    if isinstance(context_candidates, Exception):
        logger.error("multi_agent_optimization: context detector failed: %s", context_candidates)
        context_candidates = []
    if isinstance(orchestration_candidates, Exception):
        logger.error("multi_agent_optimization: orchestration detector failed: %s", orchestration_candidates)
        orchestration_candidates = []
    context = context_candidates[0] if context_candidates else None
    orchestration = orchestration_candidates[0] if orchestration_candidates else None
    if context is None and orchestration is None:
        return []

    candidates = [candidate for candidate in (context, orchestration) if candidate is not None]
    bands = [candidate.payload.get("savings_band", {}) for candidate in candidates]
    savings_band = {
        key: round(sum(float(band.get(key, 0) or 0) for band in bands), 2)
        for key in ("low", "mid", "high")
    }
    context_payload = context.payload if context else {}
    orchestration_payload = orchestration.payload if orchestration else {}
    context_tokens_per_day = float(context_payload.get("mean_excess_tokens_per_chain", 0) or 0) * float(context_payload.get("calls_per_day", 0) or 0)
    orchestration_tokens_per_day = float(orchestration_payload.get("mean_duplicated_tokens", 0) or 0) * float(orchestration_payload.get("spawn_events_per_day", 0) or 0)
    context_evidence = context_payload.get("detection_evidence", {})
    orchestration_evidence = orchestration_payload.get("detection_evidence", {})
    evidence_samples = list(orchestration_evidence.get("samples", []))[:3] if isinstance(orchestration_evidence, dict) else []
    payload = {
        "feature": feature,
        "current_model": next(
            (candidate.payload.get("current_model") for candidate in candidates if candidate.payload.get("current_model")),
            None,
        ),
        "avoidable_handoff_tokens_per_day": round(context_tokens_per_day + orchestration_tokens_per_day),
        "handoff_events_per_day": round(
            float(context_payload.get("calls_per_day", 0) or 0)
            + float(orchestration_payload.get("spawn_events_per_day", 0) or 0), 1,
        ),
        "handoff_overlap_ratio": orchestration_payload.get("avg_duplication_ratio"),
        "duplicated_tokens_per_handoff": orchestration_payload.get("mean_duplicated_tokens"),
        "savings_band": savings_band,
        "savings_basis": "avoidable input tokens across multi-agent handoffs",
        "detection_evidence": {
            "version": 1,
            "kind": "parent_child_overlap",
            "samples": evidence_samples,
        },
    }
    return [ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="multi_agent_optimization",
        scope={"feature": feature},
        scope_hash=compute_scope_hash({"feature": feature}),
        est_savings_usd_yr=savings_band["mid"],
        quality_risk="none",
        payload=payload,
    )]
