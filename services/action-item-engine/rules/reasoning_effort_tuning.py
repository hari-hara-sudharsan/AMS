"""Rule: reasoning_effort_tuning — over-provisioned reasoning/thinking effort.

Trigger: mean reasoning-token share (reasoning_tokens / (reasoning_tokens + output_tokens))
         > REASONING_SHARE_THRESHOLD (default 0.5) across scoped observations.
Data source: Langfuse observations usage_details (provider-reported reasoning_tokens key,
             when the underlying model/provider exposes it) for (project, feature).
quality_risk: none (ADR-0017: no real eval_runner replay path for this kind — see
             knowledge/decisions/ADR-0017. Ships unverified until real replay logic
             is built.)
payload: {"routing_update": {"effort_from": "high", "effort_to": "medium"}, "feature": feature}

Not every model/provider reports reasoning tokens as a distinct usage key. When absent
for the scoped window, this rule has no reliable signal and returns [] rather than guessing.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_DEFAULT_MIN_OBS = 30
_DEFAULT_REASONING_SHARE_THRESHOLD = 0.5
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10
_REASONING_USAGE_KEYS = ("reasoning_tokens", "reasoning", "thinking_tokens", "thinking")
_ONE_TIER_DOWN_FACTOR = 0.5  # conservative: assume one effort tier down halves reasoning tokens


def _reasoning_tokens(obs) -> Optional[int]:
    usage = getattr(obs, "usage_details", None) or {}
    if not isinstance(usage, dict):
        return None
    for key in _REASONING_USAGE_KEYS:
        val = usage.get(key)
        if isinstance(val, (int, float)):
            return int(val)
    return None


async def evaluate_reasoning_effort_tuning(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    reasoning_share_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate reasoning_effort_tuning rule for a specific (project, feature).

    Returns [] on any error, insufficient data, or absent reasoning-token signal.
    """
    share_threshold = reasoning_share_threshold if reasoning_share_threshold is not None else float(
        os.environ.get("REASONING_SHARE_THRESHOLD", str(_DEFAULT_REASONING_SHARE_THRESHOLD))
    )
    min_obs = int(os.environ.get("REASONING_EFFORT_MIN_OBS", str(_DEFAULT_MIN_OBS)))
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
            logger.warning("reasoning_effort_tuning: observations.get_many error: %s", exc)
            break

    if len(scoped_obs) < min_obs:
        return []

    # Only observations that carry a distinct reasoning-token usage key count as signal.
    reasoning_pairs: list[tuple[int, int]] = []
    for o in scoped_obs:
        r_tokens = _reasoning_tokens(o)
        if r_tokens is None:
            continue
        usage = getattr(o, "usage_details", None) or {}
        out_tokens = usage.get("output") or 0
        reasoning_pairs.append((r_tokens, out_tokens))

    if len(reasoning_pairs) < min_obs:
        logger.info(
            "reasoning_effort_tuning: DEBUG project=%s feature=%s scoped_obs=%d reasoning_pairs=%d min_obs=%d",
            project_id, feature, len(scoped_obs), len(reasoning_pairs), min_obs,
        )
        # No provider-reported reasoning-token breakdown for this feature — no reliable signal.
        return []

    total_reasoning = sum(p[0] for p in reasoning_pairs)
    total_output = sum(p[1] for p in reasoning_pairs)
    denom = total_reasoning + total_output
    if denom == 0:
        return []
    reasoning_share = total_reasoning / denom

    if reasoning_share <= share_threshold:
        return []

    model_names = [
        getattr(o, "provided_model_name", None) or getattr(o, "model", None)
        for o in scoped_obs
    ]
    model_names = [m for m in model_names if m]
    detected_model: str | None = Counter(model_names).most_common(1)[0][0] if model_names else None

    output_pricing = registry.pricing_for(detected_model, (0.0000035, 0.0000105))
    mean_reasoning_tokens = total_reasoning / len(reasoning_pairs)
    calls_per_day = len(scoped_obs) / max(window_hours, 1) * 24

    # Conservative estimate: reasoning tokens are billed as output tokens; dropping one
    # effort tier is assumed to reduce reasoning-token volume by _ONE_TIER_DOWN_FACTOR.
    savings_per_call = mean_reasoning_tokens * _ONE_TIER_DOWN_FACTOR * output_pricing[1]
    est_savings = round(savings_per_call * calls_per_day * 365, 2)
    band = savings_band(est_savings)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    if est_savings < min_savings_usd_yr:
        return []

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="reasoning_effort_tuning",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],
        quality_risk="none",
        payload={
            "routing_update": {"effort_from": "high", "effort_to": "medium"},
            "feature": feature,
            "current_model": detected_model,
            "reasoning_token_share": round(reasoning_share, 3),
            "mean_reasoning_tokens": round(mean_reasoning_tokens, 1),
            "sample_size": len(reasoning_pairs),
            "calls_per_day": round(calls_per_day, 2),
            "savings_band": band,
            "savings_basis": (
                f"mean reasoning tokens {round(mean_reasoning_tokens, 0)} × "
                f"{_ONE_TIER_DOWN_FACTOR} reduction factor × output price × "
                f"{round(calls_per_day, 1)} calls/day × 365"
            ),
        },
    )
    logger.info(
        "reasoning_effort_tuning triggered for project=%s feature=%s reasoning_share=%.2f",
        project_id, feature, reasoning_share,
    )
    return [candidate]
