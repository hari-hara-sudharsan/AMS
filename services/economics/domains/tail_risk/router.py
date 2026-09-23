"""Tail risk: runaway and retry sessions, cost distribution, percentile spend.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /tail-risk
  GET /runaway-sessions
  GET /retry-sessions
  GET /cost-histogram
"""

from __future__ import annotations

import asyncio
import logging

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from langfuse.api import AsyncLangfuseAPI

import read_model_metrics as rmm
import read_model_sessions
from compute import _compute_percentiles, tail_risk
from fetchers import fetch_guardrail_breaches, fetch_traces
from main import get_langfuse
from models.responses import (
    CostHistogramResponse,
    HistogramBucket,
    RetrySessionsResponse,
    RunawaySession,
    RunawaySessionsResponse,
    TailRiskResponse,
)

from domains._shared import _SERVE_STALE_ERRORS, _parse_ts, cached_metric


logger = logging.getLogger(__name__)
router = APIRouter()

async def _compute_tail_risk(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    tail_ratio_threshold: float = 10.0,
) -> TailRiskResponse:
    """Core tail-risk computation. Called by the HTTP handler and the refresh loop."""
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await read_model_sessions.tail_risk(
                project, feature, from_ts, to_ts, from_dt, to_dt, tail_ratio_threshold
            )
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model tail-risk fell back to Langfuse: %s", exc)

    async def _resolve_breaches() -> set[str]:
        breach_ids = None
        if rmm.scores_read_model_enabled():
            breach_ids = await rmm.guardrail_breaches_from_mirror(from_dt, to_dt)
        if breach_ids is None:  # flag off OR read model unavailable
            breach_ids = await fetch_guardrail_breaches(client, from_dt, to_dt)
        return breach_ids

    traces_result, breach_ids = await asyncio.gather(
        fetch_traces(client, project, feature, from_dt, to_dt),
        _resolve_breaches(),
    )
    traces, truncated = traces_result
    # Intersect breach_ids with project-scoped traces to enforce multi-tenancy.
    # fetch_guardrail_breaches() returns all breach scores in the time window
    # regardless of project; only count a breach if the trace is in this project.
    project_trace_ids = {t.id for t in traces}
    guardrail_breached = bool(breach_ids & project_trace_ids)

    metrics = tail_risk(
        traces,
        guardrail_breached=guardrail_breached,
        tail_ratio_threshold=tail_ratio_threshold,
    )

    breach_count = len(breach_ids & project_trace_ids)

    return TailRiskResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        p50_cost_usd=metrics["p50_cost_usd"],
        p95_cost_usd=metrics["p95_cost_usd"],
        p99_cost_usd=metrics["p99_cost_usd"],
        max_cost_usd=metrics["max_cost_usd"],
        tail_ratio=metrics["tail_ratio"],
        p99_iterations=metrics["p99_iterations"],
        p99_retries=metrics.get("p99_retries"),
        tail_alert=metrics["tail_alert"],
        guardrail_alert=metrics["guardrail_alert"],
        tail_ratio_threshold=tail_ratio_threshold,
        task_count=metrics["task_count"],
        guardrail_breach_count=breach_count,
        truncated=truncated,
        note=metrics.get("note"),
    )

@router.get("/tail-risk", response_model=TailRiskResponse)
@cached_metric("tail-risk", TailRiskResponse)
async def get_tail_risk(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    tail_ratio_threshold: float = Query(default=10.0, gt=0.0),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> TailRiskResponse:
    """AN-03: P50/P95/P99/max per-task cost and tail ratio.

    tail_ratio = P99 / P50.
    tail_alert = True when tail_ratio > tail_ratio_threshold OR guardrail_alert.
    guardrail_alert = True when any trace has a guardrail_breach score (D-10).
    tail_ratio_threshold: default 10.0 (D-10). Configurable per-request.

    Percentiles are computed on trace.total_cost (task-level), NOT
    on Metrics V2 observation-level aggregations (avoids Pitfall 3).
    """
    return await _compute_tail_risk(client, project, feature, from_ts, to_ts, tail_ratio_threshold)

async def _compute_runaway_sessions(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    limit: int = 20,
) -> RunawaySessionsResponse:
    """Core runaway-sessions computation. Called by the HTTP handler and the refresh loop."""
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await read_model_sessions.runaway_sessions(
                project, feature, from_ts, to_ts, from_dt, to_dt, limit
            )
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model runaway-sessions fell back to Langfuse: %s", exc)

    async def _resolve_breaches() -> set[str]:
        breach_ids = None
        if rmm.scores_read_model_enabled():
            breach_ids = await rmm.guardrail_breaches_from_mirror(from_dt, to_dt)
        if breach_ids is None:  # flag off OR read model unavailable
            breach_ids = await fetch_guardrail_breaches(client, from_dt, to_dt)
        return breach_ids

    traces_result, breach_ids = await asyncio.gather(
        fetch_traces(client, project, feature, from_dt, to_dt),
        _resolve_breaches(),
    )
    traces, truncated = traces_result
    project_trace_ids = {t.id for t in traces}
    project_breach_ids = breach_ids & project_trace_ids

    costs = [float(t.total_cost or 0) for t in traces]
    pct = _compute_percentiles(costs)
    p95_threshold = pct["p95"]
    p50_baseline = pct["p50"]
    max_cost = max(costs) if costs else None
    threshold = p95_threshold or 0.0

    runaway: list[RunawaySession] = []
    for trace in traces:
        cost = float(trace.total_cost or 0)
        if cost <= threshold:
            continue
        tags = getattr(trace, "tags", None) or []
        feature_tag = next(
            (t[len("ae.feature:"):] for t in tags if isinstance(t, str) and t.startswith("ae.feature:")),
            None,
        )
        agent_tag = next(
            (t[len("ae.agent_name:"):] for t in tags if isinstance(t, str) and t.startswith("ae.agent_name:")),
            None,
        )
        iter_vals = [
            int(t.split(":", 1)[1])
            for t in tags
            if isinstance(t, str) and t.startswith("ae.iterations:")
            and t.split(":", 1)[1].isdigit()
        ]
        iterations = max(iter_vals) if iter_vals else None
        ts = getattr(trace, "timestamp", None)
        ts_str = ts.isoformat() if hasattr(ts, "isoformat") else str(ts or "")
        runaway.append(RunawaySession(
            trace_id=str(trace.id),
            name=getattr(trace, "name", None) or str(trace.id)[:12],
            cost_usd=round(cost, 2),
            timestamp=ts_str,
            feature=feature_tag,
            agent_name=agent_tag,
            guardrail_breached=trace.id in project_breach_ids,
            iterations=iterations,
        ))

    runaway.sort(key=lambda s: s.cost_usd, reverse=True)
    estimated_waste = (
        max(0.0, sum(s.cost_usd for s in runaway) - p50_baseline * len(runaway))
        if p50_baseline is not None and runaway
        else None
    )

    return RunawaySessionsResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        sessions=runaway[:limit],
        p95_threshold_usd=p95_threshold,
        total_above_threshold=len(runaway),
        max_cost_usd=round(max_cost, 2) if max_cost is not None else None,
        estimated_waste_usd=round(estimated_waste, 2) if estimated_waste is not None else None,
        truncated=truncated,
    )

@router.get("/runaway-sessions", response_model=RunawaySessionsResponse)
@cached_metric("runaway-sessions-v2", RunawaySessionsResponse)
async def get_runaway_sessions(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> RunawaySessionsResponse:
    """Traces with cost above P95 threshold, sorted by cost desc."""
    return await _compute_runaway_sessions(client, project, feature, from_ts, to_ts, limit)

@router.get("/retry-sessions", response_model=RetrySessionsResponse)
@cached_metric("retry-sessions", RetrySessionsResponse)
async def get_retry_sessions(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> RetrySessionsResponse:
    """Traces in an agent retry loop (ae.retries > 0; legacy fallback ae.iterations > 1).

    Used to source the Agent Retry Trend bars in the tail-risk dashboard.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await read_model_sessions.retry_sessions(
                project, feature, from_ts, to_ts, from_dt, to_dt, limit
            )
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model retry-sessions fell back to Langfuse: %s", exc)

    async def _resolve_breaches() -> set[str]:
        breach_ids = None
        if rmm.scores_read_model_enabled():
            breach_ids = await rmm.guardrail_breaches_from_mirror(from_dt, to_dt)
        if breach_ids is None:  # flag off OR read model unavailable
            breach_ids = await fetch_guardrail_breaches(client, from_dt, to_dt)
        return breach_ids

    traces_result, breach_ids = await asyncio.gather(
        fetch_traces(client, project, feature, from_dt, to_dt),
        _resolve_breaches(),
    )
    traces, truncated = traces_result
    project_trace_ids = {t.id for t in traces}
    project_breach_ids = breach_ids & project_trace_ids

    retry_sessions: list[RunawaySession] = []
    for trace in traces:
        tags = getattr(trace, "tags", None) or []
        iter_vals = [
            int(t.split(":", 1)[1])
            for t in tags
            if isinstance(t, str) and t.startswith("ae.iterations:")
            and t.split(":", 1)[1].isdigit()
        ]
        iterations = max(iter_vals) if iter_vals else None
        # ae.retries: failure→re-attempt transitions (agent retry loops). Langfuse
        # merges tags across calls sharing a trace_id, so take the MAX stamp.
        retry_vals = [
            int(t.split(":", 1)[1])
            for t in tags
            if isinstance(t, str) and t.startswith("ae.retries:")
            and t.split(":", 1)[1].isdigit()
        ]
        retry_count = max(retry_vals) if retry_vals else None
        # ae.tool_repeats: consecutive same-tool calls (stamped only when > 0).
        repeat_vals = [
            int(t.split(":", 1)[1])
            for t in tags
            if isinstance(t, str) and t.startswith("ae.tool_repeats:")
            and t.split(":", 1)[1].isdigit()
        ]
        tool_repeats = max(repeat_vals) if repeat_vals else None
        if retry_count is not None:
            # New SDK: failure-driven re-attempts OR repeated-tool-call loops.
            if retry_count <= 0 and not (tool_repeats or 0) > 0:
                continue
        elif iterations is None or iterations <= 1:
            # Legacy traces (no ae.retries tag): fall back to iterations > 1.
            continue
        feature_tag = next(
            (t[len("ae.feature:"):] for t in tags if isinstance(t, str) and t.startswith("ae.feature:")),
            None,
        )
        agent_tag = next(
            (t[len("ae.agent_name:"):] for t in tags if isinstance(t, str) and t.startswith("ae.agent_name:")),
            None,
        )
        cost = float(trace.total_cost or 0)
        ts = getattr(trace, "timestamp", None)
        ts_str = ts.isoformat() if hasattr(ts, "isoformat") else str(ts or "")
        retry_sessions.append(RunawaySession(
            trace_id=str(trace.id),
            name=getattr(trace, "name", None) or str(trace.id)[:12],
            cost_usd=round(cost, 2),
            timestamp=ts_str,
            feature=feature_tag,
            agent_name=agent_tag,
            guardrail_breached=trace.id in project_breach_ids,
            iterations=iterations,
            retries=retry_count,
            tool_repeats=tool_repeats,
        ))

    retry_sessions.sort(key=lambda s: s.cost_usd, reverse=True)

    return RetrySessionsResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        sessions=retry_sessions[:limit],
        total_retry_sessions=len(retry_sessions),
        truncated=truncated,
    )

@router.get("/cost-histogram", response_model=CostHistogramResponse)
@cached_metric("cost-histogram", CostHistogramResponse)
async def get_cost_histogram(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    num_buckets: int = Query(default=10, ge=3, le=50),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> CostHistogramResponse:
    """Session cost distribution split into equal-width buckets.

    Bucket width = (max_cost - min_cost) / num_buckets.
    Traces with null total_cost are excluded.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await rmm.cost_histogram(project, feature, from_ts, to_ts, from_dt, to_dt, num_buckets)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model cost-histogram fell back to Langfuse: %s", exc)

    traces, _ = await fetch_traces(client, project, feature, from_dt, to_dt)
    costs = [float(t.total_cost) for t in traces if t.total_cost is not None]

    if not costs:
        return CostHistogramResponse(
            project=project,
            window_from=from_ts,
            window_to=to_ts,
            buckets=[],
            task_count=0,
            min_cost_usd=None,
            max_cost_usd=None,
            mean_cost_usd=None,
        )

    min_cost = min(costs)
    max_cost = max(costs)
    mean_cost = sum(costs) / len(costs)

    if max_cost == min_cost:
        buckets = [HistogramBucket(
            bucket_min_usd=round(min_cost, 6),
            bucket_max_usd=round(max_cost, 6),
            count=len(costs),
            pct_of_total=100.0,
        )]
    else:
        bucket_width = (max_cost - min_cost) / num_buckets
        counts = [0] * num_buckets
        for cost in costs:
            idx = min(int((cost - min_cost) / bucket_width), num_buckets - 1)
            counts[idx] += 1
        buckets = [
            HistogramBucket(
                bucket_min_usd=round(min_cost + i * bucket_width, 6),
                bucket_max_usd=round(min_cost + (i + 1) * bucket_width, 6),
                count=counts[i],
                pct_of_total=round(100.0 * counts[i] / len(costs), 1),
            )
            for i in range(num_buckets)
        ]

    return CostHistogramResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        buckets=buckets,
        task_count=len(costs),
        min_cost_usd=round(min_cost, 6),
        max_cost_usd=round(max_cost, 6),
        mean_cost_usd=round(mean_cost, 6),
    )
