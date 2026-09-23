"""Rule: multi_agent_orchestration_optimization — parent context duplicated into each spawn.

Trigger: mean verbatim-overlap ratio between a parent (orchestrator) observation's input
         and each immediate child observation's input > DUPLICATION_THRESHOLD (default 0.5)
         across scoped multi-hop traces for (project, feature).
Data source: Langfuse observations, grouped into parent/child trees via
             parent_observation_id (rules/_hierarchy_util.py).
quality_risk: none (ADR-0017: no real eval_runner replay path for this kind — see
             knowledge/decisions/ADR-0017. Ships unverified until real replay logic
             is built.)
payload: {"feature": feature, "avg_duplication_ratio": ..., "savings_band": band}

Distinct from multi_agent_context_optimization: that rule measures growth ACROSS
sequential hops (hop N's input vs hop N-1's); this rule measures duplication FROM the
parent INTO each child at spawn time — the parent's content verbatim-copied into every
sub-agent it spawns, rather than growing hop-over-hop.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from difflib import SequenceMatcher
import uuid
import httpx
from datetime import datetime, timedelta, timezone
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._hierarchy_util import ObservationNode, build_trace_trees
from rules._langfuse_util import savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_DEFAULT_MIN_SPAWN_EVENTS = 20
_DEFAULT_DUPLICATION_THRESHOLD = 0.5
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10
_EVIDENCE_SAMPLE_LIMIT = 3
_SUGGESTION_MAX_CONTEXT_CHARS = 12_000


def _normalize_words(text: Optional[str]) -> Optional[set[str]]:
    if not text:
        return None
    normalized = re.sub(r"\s+", " ", text).strip().lower()
    if not normalized:
        return None
    return set(normalized.split())


def _overlap_ratio(parent_text: Optional[str], child_text: Optional[str]) -> Optional[float]:
    """Fraction of parent's distinct words also found verbatim in the child's input.

    None when either side lacks content (e.g. dropped at Collector in prod, same
    caveat as enable_cache.py's near-duplicate detection).
    """
    parent_words = _normalize_words(parent_text)
    child_words = _normalize_words(child_text)
    if not parent_words or not child_words:
        return None
    return len(parent_words & child_words) / len(parent_words)


def _suggested_child_context(parent_text: Optional[str], child_text: Optional[str]) -> str:
    """Return ordered child-only diff hunks, rather than a lossy word-set diff.

    SequenceMatcher preserves context order and only removes contiguous copied
    spans. Inserted/replaced child spans form a reviewable focused handoff.
    """
    if not child_text:
        return ""
    parent_tokens = (parent_text or "").split()
    child_tokens = child_text.split()
    matcher = SequenceMatcher(a=parent_tokens, b=child_tokens, autojunk=False)
    return " ".join(
        " ".join(child_tokens[j1:j2])
        for tag, _, _, j1, j2 in matcher.get_opcodes()
        if tag in ("insert", "replace")
    ).strip()


async def _llm_suggested_child_context(
    litellm_client: Optional[httpx.AsyncClient], project: str, feature: str,
    parent_text: Optional[str], child_text: Optional[str], fallback: str,
) -> tuple[str, str]:
    """Generate an attributed, reviewable sub-agent handoff; fall back to diff."""
    if litellm_client is None or not child_text:
        return fallback, "sequence_diff"
    try:
        response = await litellm_client.post(
            "/chat/completions",
            json={
                "model": os.environ.get("AEP_CONTEXT_SUGGESTION_MODEL", "tier-low"),
                "max_tokens": 1200,
                "cache": {"no-cache": True},
                # This is Action Item Engine platform work, not workload executed
                # by the project being analysed. Attribute it to the shared
                # default bucket so its evaluator spend cannot pollute that
                # project's teams, task volume, or model-usage metrics.
                "metadata": {"tags": [
                    "ae.project:default", "ae.team:aep-platform",
                    "ae.environment:system", "ae.feature:agent-economics",
                    "ae.usecase:optimization-suggestion",
                    "ae.agent_name:aep-context-optimizer", "ae.operation:context-suggestion",
                ]},
                "messages": [
                    {"role": "system", "content": "Create a minimal context handoff for a spawned sub-agent. Remove parent content copied into the child input, retain child-specific instructions and any facts necessary for the child task, and do not invent facts. Return JSON only: {\"suggested_context\": \"...\"}."},
                    {"role": "user", "content": f"PARENT CONTEXT:\n{(parent_text or '')[:_SUGGESTION_MAX_CONTEXT_CHARS]}\n\nCHILD INPUT:\n{child_text[:_SUGGESTION_MAX_CONTEXT_CHARS]}"},
                ],
            }, timeout=30.0,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.DOTALL)
        suggested = json.loads(match.group(0) if match else content).get("suggested_context", "")
        if isinstance(suggested, str) and suggested.strip():
            return suggested.strip(), "llm"
    except Exception as exc:
        detail = ""
        if isinstance(exc, httpx.HTTPStatusError):
            detail = exc.response.text[:500]
        logger.warning("multi_agent_orchestration_optimization: context suggestion failed: %s %s", exc, detail)
    return fallback, "sequence_diff"


def _iter_parent_child_pairs(roots: list[ObservationNode]) -> list[tuple[ObservationNode, ObservationNode]]:
    pairs: list[tuple[ObservationNode, ObservationNode]] = []

    def _walk(node: ObservationNode) -> None:
        for child in node.children:
            pairs.append((node, child))
            _walk(child)

    for root in roots:
        _walk(root)
    return pairs


async def evaluate_multi_agent_orchestration_optimization(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    duplication_threshold: Optional[float] = None,
    litellm_client: Optional[httpx.AsyncClient] = None,
) -> list[ActionItemCandidate]:
    """Evaluate multi_agent_orchestration_optimization rule for a specific (project, feature).

    Returns [] on any error, insufficient spawn events, or absent input content.
    """
    threshold = duplication_threshold if duplication_threshold is not None else float(
        os.environ.get("DUPLICATION_THRESHOLD", str(_DEFAULT_DUPLICATION_THRESHOLD))
    )
    min_spawn_events = int(os.environ.get("MULTI_AGENT_ORCH_MIN_SPAWNS", str(_DEFAULT_MIN_SPAWN_EVENTS)))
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
            logger.warning("multi_agent_orchestration_optimization: observations.get_many error: %s", exc)
            break

    if not scoped_obs:
        return []

    trees = build_trace_trees(scoped_obs)
    all_pairs: list[tuple[ObservationNode, ObservationNode]] = []
    for roots in trees.values():
        all_pairs.extend(_iter_parent_child_pairs(roots))
    logger.info(
        "multi_agent_orchestration_optimization: DEBUG project=%s feature=%s scoped_obs=%d trees=%d all_pairs=%d",
        project_id, feature, len(scoped_obs), len(trees), len(all_pairs),
    )

    overlap_ratios: list[float] = []
    duplicated_tokens: list[int] = []
    evidence_pairs: list[dict] = []
    for parent, child in all_pairs:
        ratio = _overlap_ratio(parent.input_text, child.input_text)
        if ratio is None:
            continue
        overlap_ratios.append(ratio)
        duplicated = int(child.input_tokens * ratio)
        duplicated_tokens.append(duplicated)
        evidence_pairs.append({"trace_id": str(getattr(parent.obs, "trace_id", "") or ""), "overlap_ratio": round(ratio, 3), "duplicated_tokens": duplicated, "parent": {"observation_id": parent.obs_id, "input": parent.input_text or "", "input_tokens": parent.input_tokens}, "child": {"observation_id": child.obs_id, "input": child.input_text or "", "input_tokens": child.input_tokens}, "suggested_context": _suggested_child_context(parent.input_text, child.input_text)})

    if len(overlap_ratios) < min_spawn_events:
        return []

    avg_duplication_ratio = sum(overlap_ratios) / len(overlap_ratios)
    logger.info(
        "multi_agent_orchestration_optimization: DEBUG project=%s feature=%s all_pairs=%d overlap_ratios=%d avg_ratio=%.3f threshold=%.3f",
        project_id, feature, len(all_pairs), len(overlap_ratios), avg_duplication_ratio, threshold,
    )
    if avg_duplication_ratio <= threshold:
        return []

    model_names = [
        getattr(child.obs, "provided_model_name", None) or getattr(child.obs, "model", None)
        for _, child in all_pairs
    ]
    model_names = [m for m in model_names if m]
    from collections import Counter as _Counter
    detected_model: str | None = _Counter(model_names).most_common(1)[0][0] if model_names else None
    input_pricing = registry.pricing_for(detected_model, (0.0000035, 0.0000105))

    mean_duplicated_tokens = sum(duplicated_tokens) / len(duplicated_tokens)
    spawn_events_per_day = len(overlap_ratios) / max(window_hours, 1) * 24

    savings_per_spawn = mean_duplicated_tokens * input_pricing[0]
    est_savings = round(savings_per_spawn * spawn_events_per_day * 365, 2)
    band = savings_band(est_savings)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    logger.info(
        "multi_agent_orchestration_optimization: DEBUG project=%s feature=%s est_savings=%.4f min_savings=%.2f mean_duplicated_tokens=%.1f spawn_events_per_day=%.2f detected_model=%s",
        project_id, feature, est_savings, min_savings_usd_yr, mean_duplicated_tokens, spawn_events_per_day, detected_model,
    )
    if est_savings < min_savings_usd_yr:
        return []

    strongest_evidence = sorted(evidence_pairs, key=lambda s: s["overlap_ratio"], reverse=True)[:_EVIDENCE_SAMPLE_LIMIT]
    # Generate every displayed handoff concurrently. Three sequential 30-second
    # calls consumed the rule's entire 120-second budget before evidence could be
    # persisted; gathering them makes the added latency one shared 30-second cap.
    suggestions = await asyncio.gather(*[
        _llm_suggested_child_context(
            litellm_client, str(project_id), feature,
            str(evidence["parent"]["input"]), str(evidence["child"]["input"]),
            str(evidence["suggested_context"]),
        )
        for evidence in strongest_evidence
    ])
    for evidence, (suggested, source) in zip(strongest_evidence, suggestions):
        evidence["suggested_context"] = suggested
        evidence["suggested_context_source"] = source

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="multi_agent_orchestration_optimization",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],
        quality_risk="none",
        payload={
            "feature": feature,
            "current_model": detected_model,
            "avg_duplication_ratio": round(avg_duplication_ratio, 3),
            "mean_duplicated_tokens": round(mean_duplicated_tokens, 1),
            "sample_size": len(overlap_ratios),
            "spawn_events_per_day": round(spawn_events_per_day, 2),
            "savings_band": band,
            "savings_basis": (
                f"mean duplicated tokens {round(mean_duplicated_tokens, 0)} per spawn "
                f"({round(avg_duplication_ratio, 2)} overlap ratio) × input price × "
                f"{round(spawn_events_per_day, 1)} spawn events/day × 365"
            ),
            "detection_evidence": {"version": 2, "kind": "parent_child_overlap", "aggregate_overlap_ratio": round(avg_duplication_ratio, 3), "samples": strongest_evidence},
        },
    )
    logger.info(
        "multi_agent_orchestration_optimization triggered for project=%s feature=%s avg_duplication_ratio=%.2f",
        project_id, feature, avg_duplication_ratio,
    )
    return [candidate]
