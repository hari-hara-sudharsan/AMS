"""Rule: runaway_risk — detect tasks with extreme cost/iteration tail ratios.

Trigger: tail_ratio > RUNAWAY_TAIL_RATIO_T OR p99_iterations > RUNAWAY_P99_ITER_N
Data source: Economics Service /metrics/tail-risk (D-05)
quality_risk: none (no model change implied)
payload: {"max_budget": p99_cost * 1.5, "budget_duration": "1d"}
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import annualize, scaled_band

logger = logging.getLogger(__name__)

_DEFAULT_TAIL_RATIO_T = 10.0
_DEFAULT_P99_ITER_N = 25
_DEFAULT_AVOIDABLE_SHARE = 0.1  # share of tasks assumed to incur the p99-vs-p50 overage


async def evaluate_runaway_risk(
    project_id: uuid.UUID,
    window_hours: int,
    economics_client: httpx.AsyncClient,
    langfuse: AsyncLangfuseAPI,
    tail_ratio_threshold: Optional[float] = None,
    p99_iter_threshold: Optional[int] = None,
) -> list[ActionItemCandidate]:
    """Evaluate runaway_risk rule for all features under project_id.

    Returns list of ActionItemCandidates (one per triggered feature/project scope).
    Returns [] on any error — rules are best-effort, never crash the scheduler.
    """
    t_ratio = tail_ratio_threshold if tail_ratio_threshold is not None else float(
        os.environ.get("RUNAWAY_TAIL_RATIO_T", str(_DEFAULT_TAIL_RATIO_T))
    )
    t_iter = p99_iter_threshold if p99_iter_threshold is not None else int(
        os.environ.get("RUNAWAY_P99_ITER_N", str(_DEFAULT_P99_ITER_N))
    )

    now = datetime.now(timezone.utc)
    window_from = (now - timedelta(hours=window_hours)).isoformat()
    window_to = now.isoformat()

    try:
        resp = await economics_client.get(
            "/metrics/tail-risk",
            params={
                "project": str(project_id),
                "feature": "*",
                "from": window_from,
                "to": window_to,
            },
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.warning("runaway_risk: economics_client error: %s (%s)", exc or "no message", type(exc).__name__)
        return []

    tail_ratio = data.get("tail_ratio")
    p99_iter = data.get("p99_iterations")
    p99_cost = data.get("p99_cost_usd")
    p50_cost = data.get("p50_cost_usd") or 0.0
    task_count = data.get("task_count") or 0

    triggered = (
        (tail_ratio is not None and tail_ratio > t_ratio)
        or (p99_iter is not None and p99_iter > t_iter)
    )
    if not triggered:
        return []

    scope = {"project": str(project_id)}
    # Savings band models AVOIDABLE EXCESS (risk avoidance, not guaranteed cost
    # reduction): the tail overage Σ max(0, session_cost − p50) approximated from
    # aggregates as (p99−p50) × task_count × avoidable_share, annualized. Factors
    # low ×0.5 / mid ×0.8 / high ×1.0 reflect that not all excess is recoverable.
    avoidable_share = float(os.environ.get("RUNAWAY_AVOIDABLE_SHARE", str(_DEFAULT_AVOIDABLE_SHARE)))
    excess_per_task = max(0.0, (p99_cost or 0.0) - p50_cost)
    window_excess = excess_per_task * task_count * avoidable_share
    base_annual = annualize(window_excess, window_hours)
    band = scaled_band(base_annual, 0.5, 0.8, 1.0)

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="runaway_risk",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],  # point estimate = savings_band mid
        quality_risk="none",
        payload={
            "_litellm_endpoint": "/key/generate",
            "max_budget": round((p99_cost or 0.0) * 1.5, 4),
            "budget_duration": "1d",
            "metadata": {"tags": [f"ae.project:{project_id}"]},
            "savings_band": band,
            "savings_basis": (
                f"avoidable tail excess (p99 ${round(p99_cost or 0.0, 4)} − p50 ${round(p50_cost, 4)}) "
                f"× {task_count} tasks × {avoidable_share} share annualized (risk avoidance)"
            ),
        },
    )
    logger.info(
        "runaway_risk triggered for project=%s tail_ratio=%s p99_iter=%s",
        project_id, tail_ratio, p99_iter,
    )
    return [candidate]
