"""Overview roll-ups: the Langfuse-backed /overview and the Postgres read-model /overview-v2.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /overview-v2
  GET /overview
"""

from __future__ import annotations

import asyncio

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from langfuse.api import AsyncLangfuseAPI

import database
import read_model_metrics as rmm
from compute import cost_per_outcome, cost_per_task, tail_risk, unit_trend
from fetchers import fetch_guardrail_breaches, fetch_outcome_scores, fetch_traces
from main import get_langfuse
from models.responses import (
    CostPerOutcomeResponse,
    CostPerTaskResponse,
    MetricsOverviewResponse,
    TailRiskResponse,
    TrendResponse,
)
from read_model import get_or_compute_overview, parse_window

from domains._shared import _parse_ts


router = APIRouter()

@router.get("/overview-v2")
async def get_overview_v2(
    project: str | None = None,
    window: str = "7d",
    from_ts: Annotated[str | None, Query(alias="from")] = None,
    to_ts: Annotated[str | None, Query(alias="to")] = None,
) -> dict:
    """Postgres-only overview bundle for the dashboard hot path.

    This endpoint reads AEP-owned read-model tables/snapshots only. It does not
    call Langfuse or LiteLLM HTTP APIs. When the read model has no facts yet, it
    returns a complete empty payload with freshness metadata.
    """
    maker = database.get_session_maker()
    if maker is None:
        database.create_engine()
        maker = database.get_session_maker()
    if maker is None:
        raise HTTPException(status_code=503, detail="Postgres read model unavailable")

    window_label, from_dt, to_dt = parse_window(window, from_ts=from_ts, to_ts=to_ts)
    project_key = project or "all"
    async with maker() as session:
        return await get_or_compute_overview(session, project_key, window_label, from_dt, to_dt)

@router.get("/overview", response_model=MetricsOverviewResponse)
async def get_overview(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    outcome_threshold: float = Query(default=0.7, ge=0.0, le=1.0),
    tail_ratio_threshold: float = Query(default=10.0, gt=0.0),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> MetricsOverviewResponse:
    """Bundle KPI metrics for the team dashboard using one shared trace fetch."""
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    window_length = to_dt - from_dt
    comp_from_dt = from_dt - window_length
    comp_to_dt = from_dt

    async def _resolve_outcome_scores() -> dict[str, float]:
        outcome_scores = None
        if rmm.scores_read_model_enabled():
            outcome_scores = await rmm.outcome_scores_from_mirror(from_dt, to_dt, outcome_threshold=outcome_threshold)
        if outcome_scores is None:  # flag off OR read model unavailable
            outcome_scores = await fetch_outcome_scores(client, from_dt, to_dt, outcome_threshold=outcome_threshold)
        return outcome_scores

    async def _resolve_breaches() -> set[str]:
        breach_ids = None
        if rmm.scores_read_model_enabled():
            breach_ids = await rmm.guardrail_breaches_from_mirror(from_dt, to_dt)
        if breach_ids is None:  # flag off OR read model unavailable
            breach_ids = await fetch_guardrail_breaches(client, from_dt, to_dt)
        return breach_ids

    if rmm.read_model_enabled() and await rmm.facts_present(project, feature, from_dt, to_dt) is False:
        # Cleared/absent mirror: return an empty overview instead of reading stale
        # Langfuse. (v1 is a fallback; the dashboard normally uses overview-v2.)
        traces, truncated = [], False
        prev_traces, prev_truncated = [], False
        outcome_scores = {}
        breach_ids = set()
    else:
        traces_result, prev_traces_result, outcome_scores, breach_ids = await asyncio.gather(
            fetch_traces(client, project, feature, from_dt, to_dt),
            fetch_traces(client, project, feature, comp_from_dt, comp_to_dt),
            _resolve_outcome_scores(),
            _resolve_breaches(),
        )

        traces, truncated = traces_result
        prev_traces, prev_truncated = prev_traces_result

    task_metrics = cost_per_task(traces)
    outcome_metrics = cost_per_outcome(traces, outcome_trace_ids=set(outcome_scores.keys()))

    project_trace_ids = {t.id for t in traces}
    project_breach_ids = breach_ids & project_trace_ids
    tail_metrics = tail_risk(
        traces,
        guardrail_breached=bool(project_breach_ids),
        tail_ratio_threshold=tail_ratio_threshold,
    )

    def _sum_cost(trace_list: list) -> float | None:
        if not trace_list:
            return None
        return sum(float(t.total_cost or 0) for t in trace_list)

    trend_metrics = unit_trend(
        _sum_cost(traces),
        _sum_cost(prev_traces),
        len(traces) if traces else None,
        len(prev_traces) if prev_traces else None,
    )

    return MetricsOverviewResponse(
        cost_per_task=CostPerTaskResponse(
            project=project,
            feature=feature or "all",
            window_from=from_ts,
            window_to=to_ts,
            cost_per_task_usd=task_metrics["cost_per_task_usd"],
            total_cost_usd=task_metrics["total_cost_usd"],
            task_count=task_metrics["task_count"],
            truncated=truncated,
        ),
        cost_per_outcome=CostPerOutcomeResponse(
            project=project,
            feature=feature or "all",
            window_from=from_ts,
            window_to=to_ts,
            cost_per_outcome_usd=outcome_metrics["cost_per_outcome_usd"],
            outcome_threshold=outcome_threshold,
            successful_task_count=outcome_metrics["successful_task_count"],
            total_cost_usd_successful=outcome_metrics["total_cost_usd_successful"],
            truncated=truncated,
            note=outcome_metrics.get("note"),
        ),
        tail_risk=TailRiskResponse(
            project=project,
            feature=feature or "all",
            window_from=from_ts,
            window_to=to_ts,
            p50_cost_usd=tail_metrics["p50_cost_usd"],
            p95_cost_usd=tail_metrics["p95_cost_usd"],
            p99_cost_usd=tail_metrics["p99_cost_usd"],
            max_cost_usd=tail_metrics["max_cost_usd"],
            tail_ratio=tail_metrics["tail_ratio"],
            p99_iterations=tail_metrics["p99_iterations"],
            p99_retries=tail_metrics.get("p99_retries"),
            tail_alert=tail_metrics["tail_alert"],
            guardrail_alert=tail_metrics["guardrail_alert"],
            tail_ratio_threshold=tail_ratio_threshold,
            task_count=tail_metrics["task_count"],
            guardrail_breach_count=len(project_breach_ids),
            truncated=truncated,
            note=tail_metrics.get("note"),
        ),
        unit_trend=TrendResponse(
            project=project,
            feature=feature or "all",
            window_from=from_ts,
            window_to=to_ts,
            classification=trend_metrics["classification"],
            cost_per_task_current=trend_metrics["cost_per_task_current"],
            cost_per_task_previous=trend_metrics["cost_per_task_previous"],
            cost_growth_pct=trend_metrics["cost_growth_pct"],
            token_usage_current=trend_metrics["token_usage_current"],
            token_usage_previous=trend_metrics["token_usage_previous"],
            usage_growth_pct=trend_metrics["usage_growth_pct"],
            truncated=truncated or prev_truncated,
        ),
    )
