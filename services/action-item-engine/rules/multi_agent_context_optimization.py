"""Rule: multi_agent_context_optimization — context growth across sequential sub-agent hops.

Trigger: mean hop-over-hop input-token growth ratio > HOP_GROWTH_THRESHOLD (default 1.5)
         across multi-hop (>=2 observations) trace chains for (project, feature).
Data source: Langfuse observations, grouped into parent/child trees via
             parent_observation_id (rules/_hierarchy_util.py) — no economics-service
             or SDK change needed; the field already exists on every observation.
quality_risk: none (ADR-0017: eval_runner has no real replay path for this kind — the
             generic fallback judge never replays a trimmed-context call, so the
             "eval_required" gate was rubber-stamping every candidate. Ships unverified
             until real replay logic is built; see knowledge/decisions/ADR-0017.)
payload: {"feature": feature, "avg_hop_growth_ratio": ..., "savings_band": band}
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._hierarchy_util import build_trace_trees, iter_hop_chains
from rules._langfuse_util import savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_DEFAULT_MIN_MULTIHOP_CHAINS = 20
_DEFAULT_HOP_GROWTH_THRESHOLD = 1.5
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10
_EVIDENCE_SAMPLE_LIMIT = 3


async def evaluate_multi_agent_context_optimization(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    hop_growth_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate multi_agent_context_optimization rule for a specific (project, feature).

    Returns [] on any error, insufficient multi-hop data, or no growth signal.
    """
    growth_threshold = hop_growth_threshold if hop_growth_threshold is not None else float(
        os.environ.get("HOP_GROWTH_THRESHOLD", str(_DEFAULT_HOP_GROWTH_THRESHOLD))
    )
    min_chains = int(os.environ.get("MULTI_AGENT_CONTEXT_MIN_CHAINS", str(_DEFAULT_MIN_MULTIHOP_CHAINS)))
    registry = await get_registry()

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    tag_filter = json.dumps([
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_id}"]},
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
    ])
    scoped_obs = []
    cursor: str | None = None
    for _ in range(_MAX_OBS_PAGES):
        try:
            obs_result = await langfuse.observations.get_many(
                type="GENERATION",
                from_start_time=from_ts,
                to_start_time=now,
                fields="core,usage,io,model",
                filter=tag_filter,
                limit=_PAGE_SIZE,
                cursor=cursor,
            )
            batch = obs_result.data or []
            scoped_obs.extend(batch)
            cursor = getattr(obs_result.meta, "cursor", None)
            if not cursor or len(batch) < _PAGE_SIZE:
                break
        except Exception:
            logger.exception("multi_agent_context_optimization: observations.get_many failed")
            break

    if not scoped_obs:
        return []

    trees = build_trace_trees(scoped_obs)
    multi_hop_chains = []
    for roots in trees.values():
        for chain in iter_hop_chains(roots):
            if len(chain) >= 2:
                multi_hop_chains.append(chain)

    logger.info(
        "multi_agent_context_optimization: DEBUG project=%s feature=%s scoped_obs=%d trees=%d multi_hop_chains=%d min_chains=%d",
        project_id, feature, len(scoped_obs), len(trees), len(multi_hop_chains), min_chains,
    )
    if len(multi_hop_chains) < min_chains:
        return []

    growth_ratios: list[float] = []
    excess_tokens_per_chain: list[int] = []
    evidence_chains: list[dict] = []
    for chain in multi_hop_chains:
        baseline = chain[0].input_tokens
        if baseline <= 0:
            continue
        chain_excess = 0
        chain_ratios = []
        for hop in chain[1:]:
            ratio = hop.input_tokens / baseline
            chain_ratios.append(ratio)
            chain_excess += max(0, hop.input_tokens - baseline)
        if chain_ratios:
            growth_ratio = sum(chain_ratios) / len(chain_ratios)
            growth_ratios.append(growth_ratio)
            excess_tokens_per_chain.append(chain_excess)
            evidence_chains.append({"trace_id": str(getattr(chain[0].obs, "trace_id", "") or ""), "growth_ratio": round(growth_ratio, 3), "excess_tokens": chain_excess, "hops": [{"observation_id": node.obs_id, "parent_observation_id": node.parent_id, "input": node.input_text or "", "input_tokens": node.input_tokens, "output_tokens": node.output_tokens, "growth_vs_first_hop": round(node.input_tokens / baseline, 3)} for node in chain]})

    if not growth_ratios:
        return []

    avg_hop_growth_ratio = sum(growth_ratios) / len(growth_ratios)
    logger.info(
        "multi_agent_context_optimization: DEBUG project=%s feature=%s avg_hop_growth_ratio=%.3f growth_threshold=%.3f",
        project_id, feature, avg_hop_growth_ratio, growth_threshold,
    )
    if avg_hop_growth_ratio <= growth_threshold:
        return []

    model_names = [
        getattr(hop.obs, "provided_model_name", None) or getattr(hop.obs, "model", None)
        for chain in multi_hop_chains for hop in chain
    ]
    model_names = [m for m in model_names if m]
    from collections import Counter as _Counter
    detected_model: str | None = _Counter(model_names).most_common(1)[0][0] if model_names else None
    input_pricing = registry.pricing_for(detected_model, (0.0000035, 0.0000105))

    mean_excess_tokens = sum(excess_tokens_per_chain) / len(excess_tokens_per_chain)
    calls_per_day = len(multi_hop_chains) / max(window_hours, 1) * 24

    savings_per_chain = mean_excess_tokens * input_pricing[0]
    est_savings = round(savings_per_chain * calls_per_day * 365, 2)
    band = savings_band(est_savings)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    logger.info(
        "multi_agent_context_optimization: DEBUG project=%s feature=%s est_savings=%.4f min_savings=%.2f mean_excess_tokens=%.1f calls_per_day=%.2f detected_model=%s",
        project_id, feature, est_savings, min_savings_usd_yr, mean_excess_tokens, calls_per_day, detected_model,
    )
    if est_savings < min_savings_usd_yr:
        return []

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="multi_agent_context_optimization",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],
        quality_risk="none",
        payload={
            "feature": feature,
            "current_model": detected_model,
            "avg_hop_growth_ratio": round(avg_hop_growth_ratio, 3),
            "mean_excess_tokens_per_chain": round(mean_excess_tokens, 1),
            "sample_size": len(multi_hop_chains),
            "calls_per_day": round(calls_per_day, 2),
            "savings_band": band,
            "savings_basis": (
                f"mean excess input tokens {round(mean_excess_tokens, 0)} beyond first-hop "
                f"baseline × input price × {round(calls_per_day, 1)} multi-hop chains/day × 365"
            ),
            "detection_evidence": {"version": 1, "kind": "context_chain", "samples": sorted(evidence_chains, key=lambda s: s["growth_ratio"], reverse=True)[:_EVIDENCE_SAMPLE_LIMIT]},
        },
    )
    logger.info(
        "multi_agent_context_optimization triggered for project=%s feature=%s avg_hop_growth_ratio=%.2f",
        project_id, feature, avg_hop_growth_ratio,
    )
    return [candidate]
