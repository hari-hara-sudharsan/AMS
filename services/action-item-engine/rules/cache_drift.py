"""Rule: cache_drift — detect quality divergence between cache-hit and cache-miss responses.

Trigger: mean_score(cache_miss) - mean_score(cache_hit) > CACHE_DRIFT_THRESHOLD
Data source: Langfuse traces with cache_hit metadata + outcome scores (D-11)
quality_risk: eval_required (tightening cache threshold changes which calls are cached)
payload: {"tighten_similarity_threshold": true, "proposed_threshold": current + 0.02, "route": feature}

Langfuse metadata filtering: observations.get_many() does not support server-side
metadata filters (RESEARCH.md Pitfall 7). Fetch all traces and partition in Python.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import (
    annualize,
    fetch_numeric_scores_by_trace,
    fetch_scoped_traces,
    scaled_band,
    trace_cost,
    welch_t,
)

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100
_MIN_SAMPLES = 5
_DEFAULT_DRIFT_THRESHOLD = 0.15
_DEFAULT_SIMILARITY_THRESHOLD = 0.92
_DEFAULT_T_CRIT = 2.0  # |t| > 2.0 ≈ p<0.05 for moderate df — gate on significance


async def evaluate_cache_drift(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    drift_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate cache_drift rule for a specific (project, feature).

    Returns [] on any error — rules are best-effort.
    """
    threshold = drift_threshold if drift_threshold is not None else float(
        os.environ.get("CACHE_DRIFT_THRESHOLD", str(_DEFAULT_DRIFT_THRESHOLD))
    )
    current_similarity_threshold = float(
        os.environ.get("SIMILARITY_THRESHOLD", str(_DEFAULT_SIMILARITY_THRESHOLD))
    )
    t_crit = float(os.environ.get("CACHE_DRIFT_T_CRIT", str(_DEFAULT_T_CRIT)))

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
        logger.warning("cache_drift: langfuse.trace.list error: %s", exc)
        return []

    # Partition by cache_hit metadata — server-side filter not supported (Pitfall 7)
    cache_hit_ids: list[str] = []
    cache_miss_ids: list[str] = []
    for trace in traces:
        metadata = getattr(trace, "metadata", {}) or {}
        trace_id = str(getattr(trace, "id", ""))
        if not trace_id:
            continue
        if isinstance(metadata, dict) and metadata.get("cache_hit") is True:
            cache_hit_ids.append(trace_id)
        else:
            cache_miss_ids.append(trace_id)

    # Require minimum samples in both groups before computing drift
    if len(cache_hit_ids) < _MIN_SAMPLES or len(cache_miss_ids) < _MIN_SAMPLES:
        logger.debug(
            "cache_drift: insufficient samples project=%s feature=%s hit=%d miss=%d (min=%d)",
            project_id, feature, len(cache_hit_ids), len(cache_miss_ids), _MIN_SAMPLES,
        )
        return []

    # Bulk-fetch outcome scores in one paginated pass (kills the per-trace N+1),
    # then partition into hit/miss sample lists for the significance test.
    all_ids = set(cache_hit_ids) | set(cache_miss_ids)
    try:
        scores_by_trace = await fetch_numeric_scores_by_trace(langfuse, all_ids, name="outcome")
    except Exception as exc:
        logger.warning("cache_drift: bulk score fetch error: %s", exc)
        return []

    hit_scores = [v for tid in cache_hit_ids for v in scores_by_trace.get(tid, [])]
    miss_scores = [v for tid in cache_miss_ids for v in scores_by_trace.get(tid, [])]

    if not hit_scores or not miss_scores:
        logger.debug("cache_drift: no outcome scores found for project=%s feature=%s", project_id, feature)
        return []

    score_hit = sum(hit_scores) / len(hit_scores)
    score_miss = sum(miss_scores) / len(miss_scores)
    drift = score_miss - score_hit

    # Gate on BOTH effect size (drift > threshold) AND statistical significance
    # (|Welch t| > t_crit) so a noisy 0.15 gap on a few scores doesn't trigger.
    t_stat = welch_t(miss_scores, hit_scores)
    if drift <= threshold:
        return []
    if t_stat is None or t_stat <= t_crit:
        logger.debug(
            "cache_drift: drift=%.3f exceeds threshold but not significant "
            "(t=%s, t_crit=%.1f) project=%s feature=%s",
            drift, None if t_stat is None else round(t_stat, 2), t_crit, project_id, feature,
        )
        return []

    scope = {"feature": feature}
    # Savings band: recovered cost from restoring the baseline cache hit-rate.
    # (baseline_hit_rate − current_hit_rate) × calls × avg_cost, annualized.
    # mid = that value; low ×0.6, high ×1.2. Clamps to 0 when the current hit
    # rate already meets/exceeds the baseline.
    total_traces = len(cache_hit_ids) + len(cache_miss_ids)
    current_hit_rate = len(cache_hit_ids) / total_traces if total_traces else 0.0
    baseline_hit_rate = float(os.environ.get("CACHE_BASELINE_HIT_RATE", "0.85"))
    avg_cost = (
        sum(trace_cost(t) for t in traces) / len(traces) if traces else 0.0
    )
    recovered_window = max(0.0, baseline_hit_rate - current_hit_rate) * total_traces * avg_cost
    base_annual = annualize(recovered_window, window_hours)
    band = scaled_band(base_annual, 0.6, 1.0, 1.2)
    # Real, non-projected savings actually observed in the window (no extrapolation).
    observed_days = round(window_hours / 24, 3)
    observed_cost_usd = round(recovered_window, 2)
    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="cache_drift",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],  # point estimate = savings_band mid
        quality_risk="eval_required",
        initial_status="pending_eval",
        payload={
            "tighten_similarity_threshold": True,
            "proposed_threshold": round(current_similarity_threshold + 0.02, 4),
            "route": feature,
            "drift": round(drift, 3),
            "t_stat": round(t_stat, 2),
            "hit_samples": len(hit_scores),
            "miss_samples": len(miss_scores),
            "savings_band": band,
            "observed_days": observed_days,
            "observed_cost_usd": observed_cost_usd,
            "savings_basis": (
                f"(baseline {baseline_hit_rate} − current {round(current_hit_rate, 3)} hit-rate) "
                f"× {total_traces} calls × ${round(avg_cost, 4)} avg-cost annualized"
            ),
        },
    )
    logger.info(
        "cache_drift triggered for project=%s feature=%s score_miss=%.3f score_hit=%.3f drift=%.3f t=%.2f",
        project_id, feature, score_miss, score_hit, drift, t_stat,
    )
    return [candidate]
