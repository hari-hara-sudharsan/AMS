
"""Rule: batch_candidate — detect async/latency-insensitive workloads for Batch API.

Trigger: a usecase appears >= BATCH_MIN_COUNT times, carries no
         latency-sensitive SLA tag (ae.latency_sla:realtime|interactive —
         absolute veto), AND its multi-signal batchability confidence
         >= BATCH_CONFIDENCE_THRESHOLD. Confidence is a weighted blend of:
           - keyword_signal: ae.usecase matches BATCH_USECASE_SIGNALS (legacy)
           - behavioral_signal: bursty/cron-like trace arrivals + sessionless
           - prompt_signal: batch vs interactive markers in the system prompt
           - llm_classify (optional, BATCH_LLM_CLASSIFIER_ENABLED): LLM judge
             on the distinct system prompt, only for ambiguous scores, cached.
         Signals that produce no evidence are excluded and weights renormalize
         (see rules/_batch_signals.py) — keyword-only data still works.
Data source: Langfuse traces via ae.usecase / ae.latency_sla tags (D-05);
             Langfuse observations for current_model, token means and the
             system prompt (fields=core,io sample per usecase).
quality_risk: none (Batch API is a scheduling change, not quality change)
payload: {"move_to_batch_api": true, "usecase": <usecase>, "count": N,
          "current_model": <model>, "mean_input_tokens": <float>,
          "mean_output_tokens": <float>,
          "detection": {"confidence": <float>, "signals": {...}, "evidence": {...}}}
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._batch_signals import (
    AMBIGUOUS_BAND,
    DEFAULT_CONFIDENCE_THRESHOLD,
    behavioral_signal,
    combine_signals,
    extract_system_prompt,
    keyword_signal,
    llm_classifier_enabled,
    llm_classify,
    prompt_signal,
)
from rules._langfuse_util import annualize, fetch_scoped_traces, scaled_band, trace_cost
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10
_DEFAULT_BATCH_SIGNALS = ["batch", "nightly", "report", "async", "offline", "scheduled"]
_DEFAULT_MIN_COUNT = 5  # don't recommend Batch API on a single async-tagged call
_LATENCY_SENSITIVE_SLAS = {"realtime", "interactive", "online", "sync"}

_FALLBACK_INPUT = 800
_FALLBACK_OUTPUT = 300


def _get_usecase_from_tags(tags: list) -> Optional[str]:
    """Extract ae.usecase value from a list of tag strings."""
    for tag in tags:
        if isinstance(tag, str) and tag.startswith("ae.usecase:"):
            return tag[len("ae.usecase:"):]
    return None


def _get_latency_sla(tags: list) -> Optional[str]:
    """Extract ae.latency_sla value (lowercased) from a list of tag strings."""
    for tag in tags:
        if isinstance(tag, str) and tag.startswith("ae.latency_sla:"):
            return tag[len("ae.latency_sla:"):].lower()
    return None


async def _fetch_model_and_token_means(
    langfuse: AsyncLangfuseAPI,
    project_id: uuid.UUID,
    feature: str,
    from_ts: datetime,
    to_ts: datetime,
) -> tuple[str, float, float]:
    """Fetch observations for (project, feature) and return (model, mean_input, mean_output).

    Falls back to sensible defaults when observations are unavailable or lack usage data
    (model fallback = the registry's frontier-tier representative, '' when tierless).
    Mirrors the approach used in model_downgrade.
    """
    tag_filter = json.dumps([
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_id}"]},
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
    ])
    obs = []
    cursor: str | None = None
    for _ in range(_MAX_OBS_PAGES):
        try:
            result = await langfuse.observations.get_many(
                type="GENERATION",
                from_start_time=from_ts,
                to_start_time=to_ts,
                fields="core,usage,model",
                filter=tag_filter,
                limit=_PAGE_SIZE,
                cursor=cursor,
            )
            batch = result.data or []
            obs.extend(batch)
            cursor = getattr(result.meta, "cursor", None)
            if not cursor or len(batch) < _PAGE_SIZE:
                break
        except Exception as exc:
            logger.warning("batch_candidate: observations.get_many error: %s", exc)
            break

    model_names = [
        getattr(o, "provided_model_name", None) or getattr(o, "model", None)
        for o in obs
    ]
    model_names = [m for m in model_names if m]
    if model_names:
        detected_model: str = Counter(model_names).most_common(1)[0][0]
    else:
        registry = await get_registry()
        detected_model = registry.frontier_model() or ""

    input_tokens = [(getattr(o, "usage_details", None) or {}).get("input") or 0 for o in obs]
    output_tokens = [(getattr(o, "usage_details", None) or {}).get("output") or 0 for o in obs]
    mean_input = sum(input_tokens) / len(input_tokens) if input_tokens else 0.0
    mean_output = sum(output_tokens) / len(output_tokens) if output_tokens else 0.0

    if mean_input < 10:
        mean_input = _FALLBACK_INPUT
    if mean_output < 10:
        mean_output = _FALLBACK_OUTPUT

    return detected_model, mean_input, mean_output


async def _fetch_usecase_system_prompt(
    langfuse: AsyncLangfuseAPI,
    project_id: uuid.UUID,
    feature: str,
    usecase: str,
    from_ts: datetime,
    to_ts: datetime,
) -> Optional[str]:
    """Sample a few observations for the usecase (fields=core,io) and extract
    the first system prompt found. Fail-open: None on any error."""
    tag_filter = json.dumps([
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_id}"]},
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.usecase:{usecase}"]},
    ])
    limit = int(os.environ.get("BATCH_PROMPT_SAMPLE_LIMIT", "10"))
    try:
        result = await langfuse.observations.get_many(
            type="GENERATION",
            from_start_time=from_ts,
            to_start_time=to_ts,
            fields="core,io",
            filter=tag_filter,
            limit=limit,
        )
        for o in result.data or []:
            prompt = extract_system_prompt(getattr(o, "input", None))
            if prompt:
                return prompt
    except Exception as exc:
        logger.debug("batch_candidate: system-prompt fetch failed for usecase=%s: %s", usecase, exc)
    return None


async def evaluate_batch_candidate(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    litellm_client: Optional[httpx.AsyncClient] = None,
) -> list[ActionItemCandidate]:
    """Evaluate batch_candidate rule for a specific (project, feature)."""
    signals_env = os.environ.get("BATCH_USECASE_SIGNALS", "")
    signals = [s.strip().lower() for s in signals_env.split(",") if s.strip()] if signals_env else _DEFAULT_BATCH_SIGNALS
    min_count = int(os.environ.get("BATCH_MIN_COUNT", str(_DEFAULT_MIN_COUNT)))
    confidence_threshold = float(os.environ.get(
        "BATCH_CONFIDENCE_THRESHOLD", str(DEFAULT_CONFIDENCE_THRESHOLD)))

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    try:
        traces = await fetch_scoped_traces(
            langfuse,
            tags=[f"ae.project:{project_id}", f"ae.feature:{feature}"],
            from_ts=from_ts,
            to_ts=now,
            page_size=_PAGE_SIZE,
            fields="core,metrics",
        )
    except Exception as exc:
        logger.warning("batch_candidate: langfuse.trace.list error: %s", exc)
        return []

    # Collect ALL usecases (keyword match is now one weighted signal, not the
    # gate); track counts, cost, arrival timestamps, session usage, and any
    # latency-sensitive SLA seen per usecase (SLA veto stays absolute).
    matched_usecases: dict[str, int] = {}
    matched_cost: dict[str, float] = {}
    usecase_timestamps: dict[str, list[datetime]] = {}
    usecase_sessions: dict[str, list[bool]] = {}
    vetoed_usecases: set[str] = set()
    for trace in traces:
        tags = getattr(trace, "tags", []) or []
        usecase = _get_usecase_from_tags(tags)
        if not usecase:
            continue
        sla = _get_latency_sla(tags)
        if sla in _LATENCY_SENSITIVE_SLAS:
            vetoed_usecases.add(usecase)
        matched_usecases[usecase] = matched_usecases.get(usecase, 0) + 1
        matched_cost[usecase] = matched_cost.get(usecase, 0.0) + trace_cost(trace)
        ts = getattr(trace, "timestamp", None)
        if isinstance(ts, datetime):
            usecase_timestamps.setdefault(usecase, []).append(ts)
        session_id = getattr(trace, "session_id", None)
        usecase_sessions.setdefault(usecase, []).append(
            isinstance(session_id, str) and bool(session_id))

    if not matched_usecases:
        return []

    # Drop usecases that can't fire before any further Langfuse calls.
    eligible: dict[str, int] = {}
    for usecase, count in matched_usecases.items():
        if usecase in vetoed_usecases:
            logger.debug(
                "batch_candidate: veto usecase=%s — latency-sensitive SLA tag present",
                usecase,
            )
            continue
        if count < min_count:
            logger.debug(
                "batch_candidate: skip usecase=%s count=%d < min=%d",
                usecase, count, min_count,
            )
            continue
        eligible[usecase] = count

    if not eligible:
        return []

    # Fetch model + token stats once for the whole (project, feature) scope.
    current_model, mean_input, mean_output = await _fetch_model_and_token_means(
        langfuse, project_id, feature, from_ts, now,
    )

    # One action item per usecase whose combined confidence clears threshold.
    candidates = []
    for usecase, count in eligible.items():
        system_prompt = await _fetch_usecase_system_prompt(
            langfuse, project_id, feature, usecase, from_ts, now,
        )
        kw = keyword_signal(usecase, signals)
        beh, beh_evidence = behavioral_signal(
            usecase_timestamps.get(usecase, []),
            usecase_sessions.get(usecase, []),
        )
        prm, prm_evidence = prompt_signal(system_prompt)
        parts = {"keyword": kw, "behavioral": beh, "prompt": prm}
        confidence = combine_signals(parts)
        if confidence is None:
            continue

        judge_prob: Optional[float] = None
        if (
            llm_classifier_enabled()
            and system_prompt
            and abs(confidence - confidence_threshold) < AMBIGUOUS_BAND
        ):
            judge_prob = await llm_classify(litellm_client, system_prompt)
            if judge_prob is not None:
                confidence = round((confidence + judge_prob) / 2, 4)

        if confidence < confidence_threshold:
            logger.debug(
                "batch_candidate: skip usecase=%s confidence=%.3f < %.2f (signals=%s)",
                usecase, confidence, confidence_threshold, parts,
            )
            continue

        scope = {"feature": feature, "usecase": usecase}
        # Batch API discounts async workloads ~50%. Base = the usecase's window
        # spend, annualized; mid=0.5 (headline discount), low=0.4 (conservative),
        # high=0.5 (discount ceiling).
        eligible_cost_window = matched_cost.get(usecase, 0.0)
        base_annual = annualize(eligible_cost_window, window_hours)
        band = scaled_band(base_annual, 0.4, 0.5, 0.5)
        # Real, non-projected savings actually observed in the window (no
        # extrapolation) — mirrors the 0.5 Batch-API discount applied to the band.
        observed_days = round(window_hours / 24, 3)
        observed_cost_usd = round(eligible_cost_window * 0.5, 2)
        candidates.append(ActionItemCandidate(
            id=uuid.uuid4(),
            project_id=project_id,
            kind="batch_candidate",
            scope=scope,
            scope_hash=compute_scope_hash(scope),
            est_savings_usd_yr=band["mid"],  # point estimate = savings_band mid
            quality_risk="none",
            payload={
                "move_to_batch_api": True,
                "usecase": usecase,
                "count": count,
                "savings_band": band,
                "observed_days": observed_days,
                "observed_cost_usd": observed_cost_usd,
                "savings_basis": (
                    f"eligible usecase spend (${round(eligible_cost_window, 4)}) "
                    f"annualized × 0.5 Batch-API discount"
                ),
                "current_model": current_model,
                "mean_input_tokens": round(mean_input, 1),
                "mean_output_tokens": round(mean_output, 1),
                "detection": {
                    "confidence": confidence,
                    "threshold": confidence_threshold,
                    "signals": parts,
                    "llm_judge": judge_prob,
                    "evidence": {
                        "behavioral": beh_evidence,
                        "prompt": prm_evidence,
                        "system_prompt_sampled": system_prompt is not None,
                    },
                },
            },
        ))
        logger.info(
            "batch_candidate triggered for project=%s feature=%s usecase=%s count=%d "
            "model=%s confidence=%.3f signals=%s",
            project_id, feature, usecase, count, current_model, confidence, parts,
        )

    return candidates
