"""Rule: swarm_duplicate_work_detection — sibling sub-agents redoing the same work.

Trigger: mean output near-duplicate rate among sibling observations (same parent,
         concurrently/independently spawned) > SIBLING_SIMILARITY_THRESHOLD (default 0.6)
         across scoped multi-agent traces for (project, feature).
Data source: Langfuse observations, grouped into parent/child trees via
             parent_observation_id (rules/_hierarchy_util.py).
quality_risk: none (ADR-0017: no real eval_runner replay path for this kind — see
             knowledge/decisions/ADR-0017. Ships unverified until real replay logic
             is built.)
payload: {"feature": feature, "avg_sibling_similarity": ..., "redundant_call_share": ...}

Distinct from multi_agent_context_optimization (sequential hop growth) and
multi_agent_orchestration_optimization (parent-to-child duplication): this rule compares
SIBLINGS — multiple sub-agents sharing the same parent, run independently — for
near-duplicate OUTPUTS, indicating fully redundant agent invocations (e.g. two agents in
a swarm both independently extracting the same entities from the same source). Based on
the "Swarm Coordination / work reuse" pattern in an internal cost-optimization reference
document, which itself marks this pattern as not yet built.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from itertools import combinations
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._hierarchy_util import build_trace_trees, iter_sibling_groups
from rules._langfuse_util import savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_DEFAULT_MIN_SIBLING_GROUPS = 20
_DEFAULT_SIBLING_SIMILARITY_THRESHOLD = 0.6
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10
_EVIDENCE_SAMPLE_LIMIT = 3


def _normalize_text(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    normalized = re.sub(r"\s+", " ", text).strip().lower()
    return normalized or None


def _shingle_hashes(text: str, shingle_size: int = 5) -> set[str]:
    """Word-shingle hash set for near-duplicate comparison (cheap, no embeddings)."""
    words = text.split()
    if len(words) < shingle_size:
        return {hashlib.md5(text.encode()).hexdigest()}
    return {
        hashlib.md5(" ".join(words[i:i + shingle_size]).encode()).hexdigest()
        for i in range(len(words) - shingle_size + 1)
    }


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def _group_similarity(group_texts: list[str]) -> Optional[float]:
    """Mean pairwise Jaccard similarity of shingle sets across a sibling group's outputs."""
    shingle_sets = [_shingle_hashes(t) for t in group_texts if t]
    if len(shingle_sets) < 2:
        return None
    pair_scores = [_jaccard(a, b) for a, b in combinations(shingle_sets, 2)]
    return sum(pair_scores) / len(pair_scores) if pair_scores else None


async def evaluate_swarm_duplicate_work_detection(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    sibling_similarity_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate swarm_duplicate_work_detection rule for a specific (project, feature).

    Returns [] on any error, insufficient sibling-group data, or absent output content.
    """
    threshold = sibling_similarity_threshold if sibling_similarity_threshold is not None else float(
        os.environ.get("SIBLING_SIMILARITY_THRESHOLD", str(_DEFAULT_SIBLING_SIMILARITY_THRESHOLD))
    )
    min_groups = int(os.environ.get("SWARM_DUPLICATE_MIN_GROUPS", str(_DEFAULT_MIN_SIBLING_GROUPS)))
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
        except Exception as exc:
            logger.warning("swarm_duplicate_work_detection: observations.get_many error: %s", exc)
            break

    if not scoped_obs:
        return []

    trees = build_trace_trees(scoped_obs)
    all_sibling_groups = []
    for roots in trees.values():
        all_sibling_groups.extend(iter_sibling_groups(roots))
    logger.info(
        "swarm_duplicate_work_detection: DEBUG project=%s feature=%s scoped_obs=%d trees=%d sibling_groups=%d",
        project_id, feature, len(scoped_obs), len(trees), len(all_sibling_groups),
    )

    similarities: list[float] = []
    redundant_token_totals: list[int] = []
    total_token_totals: list[int] = []
    evidence_groups: list[dict] = []
    for group in all_sibling_groups:
        texts = [_normalize_text(n.output_text) for n in group]
        texts = [t for t in texts if t]
        if len(texts) < 2:
            continue
        sim = _group_similarity(texts)
        if sim is None:
            continue
        similarities.append(sim)
        group_tokens = [n.output_tokens + n.input_tokens for n in group]
        total_token_totals.append(sum(group_tokens))
        # Redundant work = all but one sibling's tokens, weighted by how similar they are.
        cheapest_kept = min(group_tokens) if group_tokens else 0
        redundant = max(0, sum(group_tokens) - cheapest_kept)
        redundant_token_totals.append(int(redundant * sim))
        evidence_groups.append({"trace_id": str(getattr(group[0].obs, "trace_id", "") or ""), "similarity": round(sim, 3), "siblings": [{"observation_id": n.obs_id, "input": n.input_text or "", "output": n.output_text or "", "input_tokens": n.input_tokens, "output_tokens": n.output_tokens} for n in group]})

    if len(similarities) < min_groups:
        return []

    avg_sibling_similarity = sum(similarities) / len(similarities)
    logger.info(
        "swarm_duplicate_work_detection: DEBUG project=%s feature=%s similarities_count=%d avg_similarity=%.3f threshold=%.3f",
        project_id, feature, len(similarities), avg_sibling_similarity, threshold,
    )
    if avg_sibling_similarity <= threshold:
        return []

    model_names = [
        getattr(n.obs, "provided_model_name", None) or getattr(n.obs, "model", None)
        for group in all_sibling_groups for n in group
    ]
    model_names = [m for m in model_names if m]
    from collections import Counter as _Counter
    detected_model: str | None = _Counter(model_names).most_common(1)[0][0] if model_names else None
    pricing = registry.pricing_for(detected_model, (0.0000035, 0.0000105))
    blended_price = (pricing[0] + pricing[1]) / 2  # redundant tokens mix input+output

    mean_redundant_tokens = sum(redundant_token_totals) / len(redundant_token_totals)
    redundant_call_share = (
        sum(redundant_token_totals) / sum(total_token_totals) if sum(total_token_totals) else 0.0
    )
    groups_per_day = len(similarities) / max(window_hours, 1) * 24

    savings_per_group = mean_redundant_tokens * blended_price
    est_savings = round(savings_per_group * groups_per_day * 365, 2)
    band = savings_band(est_savings)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    logger.info(
        "swarm_duplicate_work_detection: DEBUG project=%s feature=%s est_savings=%.4f min_savings=%.2f mean_redundant_tokens=%.1f groups_per_day=%.2f detected_model=%s",
        project_id, feature, est_savings, min_savings_usd_yr, mean_redundant_tokens, groups_per_day, detected_model,
    )
    if est_savings < min_savings_usd_yr:
        return []

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="swarm_duplicate_work_detection",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],
        quality_risk="none",
        payload={
            "feature": feature,
            "current_model": detected_model,
            "avg_sibling_similarity": round(avg_sibling_similarity, 3),
            "redundant_call_share": round(redundant_call_share, 3),
            "mean_redundant_tokens_per_group": round(mean_redundant_tokens, 1),
            "sample_size": len(similarities),
            "sibling_groups_per_day": round(groups_per_day, 2),
            "savings_band": band,
            "savings_basis": (
                f"mean redundant tokens {round(mean_redundant_tokens, 0)} per sibling group "
                f"({round(avg_sibling_similarity, 2)} output similarity) × blended token price × "
                f"{round(groups_per_day, 1)} sibling groups/day × 365"
            ),
            "detection_evidence": {"version": 1, "kind": "sibling_output_similarity", "samples": sorted(evidence_groups, key=lambda s: s["similarity"], reverse=True)[:_EVIDENCE_SAMPLE_LIMIT]},
        },
    )
    logger.info(
        "swarm_duplicate_work_detection triggered for project=%s feature=%s avg_sibling_similarity=%.2f",
        project_id, feature, avg_sibling_similarity,
    )
    return [candidate]
