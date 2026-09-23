"""Rule: model_downgrade — frontier model detected for feature.

Trigger: frontier model share > FRONTIER_MODEL_SHARE_THRESHOLD (default 50%) of
         scoped observations for (project, feature).
Data source: Langfuse observations (model name per generation) for trigger;
             Economics Service /metrics/cost-per-task for savings estimate only.
quality_risk: eval_required (model change requires quality validation)
payload: {"routing_update": {"from": "tier-high", "to": "tier-mid"}, "feature": feature,
          "candidate_model": "azure/gpt-5.6-luna"}

Langfuse scoping: server-side tag filter on observations.get_many() for
ae.project:X and ae.feature:Y — same approach as prompt_compress.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import annualize, recent_majority_model, savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_DEFAULT_FRONTIER_SHARE_THRESHOLD = 0.5
_DEFAULT_MIN_OBS = 30  # statistical floor: don't trigger on a handful of calls
_DEFAULT_SAVINGS_FACTOR = 0.40  # mid→frontier cost-reduction band midpoint
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10  # cap at 1000 observations to prevent runaway fetches

# Model/tier/pricing truth comes from the gateway's /model/info via
# rules._model_registry (customer-editable proxy_config is the source of truth;
# static fallback tables live in the registry module).


async def evaluate_model_downgrade(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    economics_client: httpx.AsyncClient,
    langfuse: AsyncLangfuseAPI,
    frontier_cost_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate model_downgrade rule for a specific (project, feature).

    Returns [] on any error — rules are best-effort.
    """
    frontier_threshold = float(
        os.environ.get("FRONTIER_MODEL_SHARE_THRESHOLD", str(_DEFAULT_FRONTIER_SHARE_THRESHOLD))
    )
    min_obs = int(os.environ.get("MODEL_DOWNGRADE_MIN_OBS", str(_DEFAULT_MIN_OBS)))
    registry = await get_registry()

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    # Scope observations server-side by project+feature tags (same approach as
    # prompt_compress) — avoids client-side trace-ID filtering that misses scoped
    # observations when the global observation pool is large.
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
                fields="core,usage,model",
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
            logger.warning("model_downgrade: observations.get_many error: %s", exc)
            break

    from collections import Counter as _Counter
    _raw_names = [
        getattr(o, "provided_model_name", None) or getattr(o, "model", None)
        for o in scoped_obs
    ]
    _model_counts = dict(_Counter(n for n in _raw_names if n).most_common())
    logger.info(
        "model_downgrade: project=%s feature=%s scoped_obs=%d models=%s",
        project_id, feature, len(scoped_obs), _model_counts,
    )

    # Statistical floor: a frontier share computed on a handful of calls is noise.
    if len(scoped_obs) < min_obs:
        logger.info(
            "model_downgrade: insufficient obs project=%s feature=%s n=%d (min=%d)",
            project_id, feature, len(scoped_obs), min_obs,
        )
        return []

    # Step 3: Check frontier model share (frontier = most expensive tier in the
    # gateway's registry). Try provided_model_name first (what the client
    # requested); fall back to model (what LiteLLM actually used).
    frontier_obs = [
        o for o in scoped_obs
        if registry.is_frontier(getattr(o, "provided_model_name", None) or getattr(o, "model", None))
    ]
    frontier_share = len(frontier_obs) / len(scoped_obs)

    logger.info(
        "model_downgrade: project=%s feature=%s frontier_share=%.2f (threshold=%.2f)",
        project_id, feature, frontier_share, frontier_threshold,
    )

    if frontier_share <= frontier_threshold:
        return []

    # Step 4: Compute savings from token counts + model pricing.
    # current model cost vs candidate (tier-mid) cost, extrapolated 30 days → annualized.
    # Recency-biased majority vote (not the full 90-day window) so the detected
    # model reflects what's deployed *now*, not months of pre-swap history.
    detected_model: str | None = recent_majority_model(scoped_obs)

    input_tokens = [(getattr(o, "usage_details", None) or {}).get("input") or 0 for o in scoped_obs]
    output_tokens = [(getattr(o, "usage_details", None) or {}).get("output") or 0 for o in scoped_obs]
    mean_input = sum(input_tokens) / len(input_tokens) if input_tokens else 0.0
    mean_output = sum(output_tokens) / len(output_tokens) if output_tokens else 0.0
    calls_per_day = len(scoped_obs) / max(window_hours, 1) * 24

    # Fallback: if Langfuse didn't return token usage, use conservative estimates
    # so that savings are non-zero and the action item is meaningful.
    _FALLBACK_INPUT = 800
    _FALLBACK_OUTPUT = 300
    if mean_input < 10:
        mean_input = _FALLBACK_INPUT
        logger.info("model_downgrade: no token usage in observations, using fallback mean_input=%d", _FALLBACK_INPUT)
    if mean_output < 10:
        mean_output = _FALLBACK_OUTPUT

    # If Langfuse didn't record a model name, use the registry's frontier tier
    # representative — the frontier-share trigger already fired, so the traffic
    # is frontier-priced. No registry frontier (tierless config) → honest skip.
    if not detected_model:
        detected_model = registry.frontier_model()
        if not detected_model:
            logger.info(
                "model_downgrade: no model name in observations and no frontier tier "
                "in registry — skipping project=%s feature=%s", project_id, feature,
            )
            return []
        logger.info("model_downgrade: no model name in observations, defaulting to frontier tier")

    # Candidate tiers strictly cheaper than the current model, cheapest first.
    # The eval gate replays each (cheapest→most expensive) and suggests the
    # cheapest tier that preserves quality. The action item's displayed target
    # is the cheapest (best-case savings); eval finalizes the actual winner.
    candidate_tiers = registry.candidate_tiers_below(detected_model)
    if not candidate_tiers:
        logger.info(
            "model_downgrade: no cheaper tier than %s for project=%s feature=%s — skipping",
            detected_model, project_id, feature,
        )
        return []
    candidate_tier = candidate_tiers[0]
    candidate_model = registry.model_for_tier(candidate_tier)

    current_pricing = registry.pricing_for(detected_model, (0.0000035, 0.0000105))
    candidate_pricing = registry.pricing_for(candidate_tier, (0.0000005, 0.0000015))

    current_cost_per_call = mean_input * current_pricing[0] + mean_output * current_pricing[1]
    candidate_cost_per_call = mean_input * candidate_pricing[0] + mean_output * candidate_pricing[1]
    savings_per_call = max(0.0, current_cost_per_call - candidate_cost_per_call)
    est_savings = round(savings_per_call * calls_per_day * 365, 2)
    band = savings_band(est_savings)
    # Real, non-projected savings actually seen across the observed calls (no
    # extrapolation) — calls_per_day * observed_days == len(scoped_obs), so this
    # is exactly savings_per_call over the sampled window.
    observed_days = round(window_hours / 24, 3)
    observed_cost_usd = round(savings_per_call * len(scoped_obs), 2)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    if est_savings < min_savings_usd_yr:
        logger.info(
            "model_downgrade: below min savings threshold project=%s feature=%s est_savings=%.2f (min=%.2f)",
            project_id, feature, est_savings, min_savings_usd_yr,
        )
        return []

    # Stable identity hash of (feature, current model → candidate model) — used to
    # detect routing drift after apply and to re-trigger when the model actually
    # changes. Deliberately excludes volatile metrics (calls_per_day, frontier_share)
    # so the hash doesn't churn every evaluation cycle.
    usage_snapshot = json.dumps({
        "feature": feature,
        "current_model": detected_model,
        "candidate_model": candidate_model,
    }, sort_keys=True)
    usage_hash = hashlib.sha256(usage_snapshot.encode()).hexdigest()

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="model_downgrade",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],  # point estimate = savings_band mid
        quality_risk="eval_required",
        initial_status="pending_eval",
        payload={
            "routing_update": {"from": "tier-high", "to": candidate_tier},
            "feature": feature,
            "current_model": detected_model,
            "candidate_model": candidate_model,
            "candidate_tier": candidate_tier,
            # Ordered cheapest→most expensive; eval tries in order and keeps the
            # cheapest tier that clears the quality gate.
            "candidate_tiers": candidate_tiers,
            "frontier_share": round(frontier_share, 3),
            "sample_size": len(scoped_obs),
            "mean_input_tokens": round(mean_input, 1),
            "mean_output_tokens": round(mean_output, 1),
            "calls_per_day": round(calls_per_day, 2),
            "savings_band": band,
            "observed_days": observed_days,
            "observed_cost_usd": observed_cost_usd,
            "savings_basis": (
                f"(current {detected_model} vs {candidate_model}) per-call cost delta "
                f"× {round(calls_per_day, 1)} calls/day × 365"
            ),
            "usage_hash": usage_hash,
        },
    )
    logger.info(
        "model_downgrade triggered for project=%s feature=%s frontier_share=%.2f",
        project_id, feature, frontier_share,
    )
    return [candidate]
