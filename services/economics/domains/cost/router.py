"""Cost shape: per task / session / outcome, per feature, trend series and token totals.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /cost-per-task
  GET /cost-per-session
  GET /cost-per-outcome
  GET /trend
  GET /cost-trend-series
  GET /cost-by-feature
  GET /token-summary
"""

from __future__ import annotations

import asyncio
import logging

from collections import defaultdict
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from langfuse.api import AsyncLangfuseAPI

import read_model_metrics as rmm
import read_model_sessions
import read_model_usage
from cache import CACHE_TTL_SECONDS, derive_window, get_cached, upsert_cache
from compute import cost_per_outcome, cost_per_task, unit_trend
from fetchers import fetch_outcome_scores, fetch_traces, fetch_trend_metrics_v2
from main import get_langfuse
from models.responses import (
    CostByFeatureResponse,
    CostPerOutcomeResponse,
    CostPerSessionResponse,
    CostPerTaskResponse,
    CostTrendSeriesResponse,
    FeatureBreakdownItem,
    TokenSummaryResponse,
    TrendResponse,
    TrendSeriesPoint,
)

from domains._shared import _SERVE_STALE_ERRORS, _defer_stale_refresh, _parse_ts, _register_bg_task, cached_metric


logger = logging.getLogger(__name__)
router = APIRouter()

async def _compute_cost_per_task(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    from_dt: datetime,
    to_dt: datetime,
) -> CostPerTaskResponse:
    """Compute cost-per-task from the Postgres read model (fallback: Langfuse)."""
    if rmm.read_model_enabled():
        try:
            rm = await rmm.cost_per_task(project, feature, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model cost-per-task fell back to Langfuse: %s", exc)
    traces, truncated = await fetch_traces(client, project, feature, from_dt, to_dt)
    metrics = cost_per_task(traces)
    return CostPerTaskResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        cost_per_task_usd=metrics["cost_per_task_usd"],
        total_cost_usd=metrics["total_cost_usd"],
        task_count=metrics["task_count"],
        truncated=truncated,
    )

@router.get("/cost-per-task", response_model=CostPerTaskResponse)
async def get_cost_per_task(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> CostPerTaskResponse:
    """AN-01: cost_per_task = sum(generation_cost) / count(distinct tasks).

    feature omitted = aggregate across all features for project.
    Fetches all traces (up to 1000) matching (project, [feature], window).
    Returns truncated=True if the 1000-trace cap was hit (D-05).
    cost_per_task_usd is null when no traces exist in the window.

    Serve-stale: returns cached row immediately when fresh (<24h); serves
    stale row and schedules a background refresh when aged (>=24h).
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    feat_key = feature or ""
    window = derive_window(from_dt, to_dt)

    payload, age = await get_cached(project, feat_key, "cost-per-task", window)

    if payload is not None and age is not None and age < CACHE_TTL_SECONDS:
        # Fresh hit — return immediately.
        return CostPerTaskResponse(**payload)

    if payload is not None and age is not None and age >= CACHE_TTL_SECONDS:
        # Stale hit — return immediately, refresh in background.
        async def _refresh():
            await _defer_stale_refresh()
            try:
                resp = await _compute_cost_per_task(
                    client, project, feature, from_ts, to_ts, from_dt, to_dt
                )
                await upsert_cache(project, feat_key, "cost-per-task", window, resp.model_dump(mode="json"))
            except Exception as exc:
                logger.warning("bg refresh cost-per-task(%s/%s/%s): %s", project, feat_key, window, exc)

        _register_bg_task(asyncio.create_task(_refresh()))
        return CostPerTaskResponse(**payload)

    # Cold miss — compute synchronously.
    response = await _compute_cost_per_task(client, project, feature, from_ts, to_ts, from_dt, to_dt)
    await upsert_cache(project, feat_key, "cost-per-task", window, response.model_dump(mode="json"))
    return response

@router.get("/cost-per-session", response_model=CostPerSessionResponse)
@cached_metric("cost-per-session", CostPerSessionResponse)
async def get_cost_per_session(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
) -> CostPerSessionResponse:
    """Cost per SESSION — one session == one multi-agent network run.

    The SDK stamps a shared session_id across all sub-agent tasks of a network
    run (ae.task(session_id=...); ADK auto-defaults to the invocation_id), so
    this answers "what does one whole network run cost?" while cost-per-task
    keeps answering per-agent cost. Single-agent traffic degrades cleanly:
    session_id == task_id, so cost-per-session == cost-per-task.

    Postgres read-model only (no Langfuse fallback — session grouping needs
    the facts table). Returns null cost + note when the read model is off.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await read_model_sessions.cost_per_session(
                project, feature, from_ts, to_ts, from_dt, to_dt
            )
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model cost-per-session unavailable: %s", exc)

    return CostPerSessionResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        cost_per_session_usd=None,
        total_cost_usd=0.0,
        session_count=0,
        task_count=0,
        avg_tasks_per_session=None,
        truncated=False,
        note="read model unavailable: session grouping requires the Postgres facts table",
    )

@router.get("/cost-per-outcome", response_model=CostPerOutcomeResponse)
@cached_metric("cost-per-outcome", CostPerOutcomeResponse)
async def get_cost_per_outcome(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    outcome_threshold: float = Query(default=0.7, ge=0.0, le=1.0),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> CostPerOutcomeResponse:
    """AN-02: cost_per_outcome for traces with outcome score >= threshold.

    outcome_threshold: default 0.7 (D-08). Configurable per-request.
    cost_per_outcome_usd: null when no outcome scores exist (D-09).
    Fetches traces (for cost) and outcome scores concurrently.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    # Fetch traces and scores concurrently
    async def _resolve_outcome_scores() -> dict[str, float]:
        outcome_scores = None
        if rmm.scores_read_model_enabled():
            outcome_scores = await rmm.outcome_scores_from_mirror(from_dt, to_dt, outcome_threshold=outcome_threshold)
        if outcome_scores is None:  # flag off OR read model unavailable
            outcome_scores = await fetch_outcome_scores(client, from_dt, to_dt, outcome_threshold=outcome_threshold)
        return outcome_scores

    if rmm.read_model_enabled():
        try:
            outcome_scores = await _resolve_outcome_scores()
            rm = await read_model_sessions.cost_per_outcome_from_mirror(
                project, feature, from_ts, to_ts, from_dt, to_dt,
                set(outcome_scores.keys()), outcome_threshold,
            )
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model cost-per-outcome fell back to Langfuse: %s", exc)

    traces_result, scores_result = await asyncio.gather(
        fetch_traces(client, project, feature, from_dt, to_dt),
        _resolve_outcome_scores(),
    )
    traces, truncated = traces_result
    outcome_scores = scores_result  # {trace_id: score_value}

    metrics = cost_per_outcome(traces, outcome_trace_ids=set(outcome_scores.keys()))

    return CostPerOutcomeResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        cost_per_outcome_usd=metrics["cost_per_outcome_usd"],
        outcome_threshold=outcome_threshold,
        successful_task_count=metrics["successful_task_count"],
        total_cost_usd_successful=metrics["total_cost_usd_successful"],
        truncated=truncated,
        note=metrics.get("note"),
    )

async def _compute_trend(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    from_dt: datetime,
    to_dt: datetime,
) -> TrendResponse:
    """Compute unit-economics trend by fetching from Langfuse."""
    if rmm.read_model_enabled():
        try:
            rm = await read_model_usage.trend(project, feature, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model trend fell back to Langfuse: %s", exc)

    window_length = to_dt - from_dt
    comp_from_dt = from_dt - window_length
    comp_to_dt = from_dt

    current_metrics, prev_metrics = await asyncio.gather(
        fetch_trend_metrics_v2(client, project, feature, from_dt, to_dt),
        fetch_trend_metrics_v2(client, project, feature, comp_from_dt, comp_to_dt),
    )

    cost_current: float | None = current_metrics.get("totalCost_sum")
    cost_previous: float | None = prev_metrics.get("totalCost_sum")
    tokens_current_raw = current_metrics.get("totalTokens_sum")
    tokens_previous_raw = prev_metrics.get("totalTokens_sum")
    tokens_current = int(tokens_current_raw) if tokens_current_raw is not None else None
    tokens_previous = int(tokens_previous_raw) if tokens_previous_raw is not None else None

    metrics = unit_trend(cost_current, cost_previous, tokens_current, tokens_previous)
    return TrendResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        classification=metrics["classification"],
        cost_per_task_current=metrics["cost_per_task_current"],
        cost_per_task_previous=metrics["cost_per_task_previous"],
        cost_growth_pct=metrics["cost_growth_pct"],
        token_usage_current=metrics["token_usage_current"],
        token_usage_previous=metrics["token_usage_previous"],
        usage_growth_pct=metrics["usage_growth_pct"],
        truncated=False,
    )

@router.get("/trend", response_model=TrendResponse)
async def get_trend(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> TrendResponse:
    """AN-04: unit-economics trend -- HEALTHY, DECAY, or INSUFFICIENT_DATA.

    Compares current window (from..to) vs previous equal-length window.
    Comparison window: (from - window_length)..from.

    HEALTHY: cost falling while token usage growing.
    DECAY: cost rising or growing faster than usage.
    INSUFFICIENT_DATA: either window has no traces.

    Serve-stale: returns cached row immediately when fresh (<24h); serves
    stale row and schedules a background refresh when aged (>=24h).
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    feat_key = feature or ""
    window = derive_window(from_dt, to_dt)

    payload, age = await get_cached(project, feat_key, "trend", window)

    if payload is not None and age is not None and age < CACHE_TTL_SECONDS:
        return TrendResponse(**payload)

    if payload is not None and age is not None and age >= CACHE_TTL_SECONDS:
        async def _refresh():
            await _defer_stale_refresh()
            try:
                resp = await _compute_trend(
                    client, project, feature, from_ts, to_ts, from_dt, to_dt
                )
                await upsert_cache(project, feat_key, "trend", window, resp.model_dump(mode="json"))
            except Exception as exc:
                logger.warning("bg refresh trend(%s/%s/%s): %s", project, feat_key, window, exc)

        _register_bg_task(asyncio.create_task(_refresh()))
        return TrendResponse(**payload)

    response = await _compute_trend(client, project, feature, from_ts, to_ts, from_dt, to_dt)
    await upsert_cache(project, feat_key, "trend", window, response.model_dump(mode="json"))
    return response

async def _compute_cost_trend_series(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    from_dt: datetime,
    to_dt: datetime,
) -> CostTrendSeriesResponse:
    """Compute daily cost trend series from the read model (fallback: Langfuse)."""
    if rmm.read_model_enabled():
        try:
            rm = await rmm.cost_trend_series(project, feature, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model cost-trend-series fell back to Langfuse: %s", exc)
    traces, _ = await fetch_traces(client, project, feature, from_dt, to_dt)

    daily: dict[str, dict] = defaultdict(lambda: {"cost_usd": 0.0, "task_count": 0, "token_count": 0})
    # Build trace_id → day map so observations can be bucketed by date
    trace_day: dict[str, str] = {}
    for trace in traces:
        ts = getattr(trace, "timestamp", None)
        if ts is None:
            continue
        day = ts.date().isoformat()
        daily[day]["cost_usd"] += float(trace.total_cost or 0)
        daily[day]["task_count"] += 1
        trace_day[str(trace.id)] = day

    # Fetch GENERATION observations to get real token counts (trace.total_tokens
    # is unreliable when instrumented via OTel/LiteLLM and is often 0).
    _OBS_PAGE = 100
    _OBS_CAP = 1000
    obs_seen = 0
    cursor: str | None = None
    while obs_seen < _OBS_CAP:
        try:
            result = await client.observations.get_many(
                type="GENERATION",
                from_start_time=from_dt,
                to_start_time=to_dt,
                fields="core,usage",
                limit=_OBS_PAGE,
                cursor=cursor,
            )
        except Exception:
            break
        for obs in result.data:
            tid = str(getattr(obs, "trace_id", "") or "")
            day = trace_day.get(tid)
            if day is None:
                continue
            usage = getattr(obs, "usage", None)
            if usage:
                inp = int(getattr(usage, "input", None) or getattr(usage, "input_tokens", None) or 0)
                out = int(getattr(usage, "output", None) or getattr(usage, "output_tokens", None) or 0)
                daily[day]["token_count"] += inp + out
        obs_seen += len(result.data)
        cursor = getattr(result.meta, "cursor", None)
        if not cursor or len(result.data) < _OBS_PAGE:
            break

    series = [
        TrendSeriesPoint(
            date=day,
            cost_usd=round(data["cost_usd"], 2),
            task_count=data["task_count"],
            token_count=data.get("token_count", 0),
        )
        for day, data in sorted(daily.items())
    ]
    return CostTrendSeriesResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        series=series,
    )

@router.get("/cost-trend-series", response_model=CostTrendSeriesResponse)
async def get_cost_trend_series(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> CostTrendSeriesResponse:
    """Daily cost + task count buckets for trend chart.

    Groups all project traces by calendar day (UTC), sums cost and counts tasks.
    Gaps (days with no activity) are omitted from the series.
    token_count is set to 0 - per-trace token data requires observation-level fetch.

    Serve-stale: returns cached row immediately when fresh (<24h); serves
    stale row and schedules a background refresh when aged (>=24h).
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    feat_key = feature or ""
    window = derive_window(from_dt, to_dt)

    payload, age = await get_cached(project, feat_key, "cost-trend-series", window)

    if payload is not None and age is not None and age < CACHE_TTL_SECONDS:
        return CostTrendSeriesResponse(**payload)

    if payload is not None and age is not None and age >= CACHE_TTL_SECONDS:
        async def _refresh():
            await _defer_stale_refresh()
            try:
                resp = await _compute_cost_trend_series(
                    client, project, feature, from_ts, to_ts, from_dt, to_dt
                )
                await upsert_cache(project, feat_key, "cost-trend-series", window, resp.model_dump(mode="json"))
            except Exception as exc:
                logger.warning("bg refresh cost-trend-series(%s/%s/%s): %s", project, feat_key, window, exc)

        _register_bg_task(asyncio.create_task(_refresh()))
        return CostTrendSeriesResponse(**payload)

    response = await _compute_cost_trend_series(client, project, feature, from_ts, to_ts, from_dt, to_dt)
    await upsert_cache(project, feat_key, "cost-trend-series", window, response.model_dump(mode="json"))
    return response

@router.get("/cost-by-feature", response_model=CostByFeatureResponse)
@cached_metric("cost-by-feature", CostByFeatureResponse)
async def get_cost_by_feature(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> CostByFeatureResponse:
    """Per-feature cost breakdown for the project.

    Extracts feature from the ae.feature:{name} tag on each trace.
    Traces without a feature tag are grouped under 'untagged'.
    Sorted by cost descending.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await rmm.cost_by_feature(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model cost-by-feature fell back to Langfuse: %s", exc)

    # Fetch all traces for the project (no feature filter — we want all features)
    traces, _ = await fetch_traces(client, project, None, from_dt, to_dt)

    feature_map: dict[str, dict] = defaultdict(lambda: {"cost_usd": 0.0, "task_count": 0})
    for trace in traces:
        tags = getattr(trace, "tags", None) or []
        feat_name = "untagged"
        for tag in tags:
            if isinstance(tag, str) and tag.startswith("ae.feature:"):
                feat_name = tag[len("ae.feature:"):]
                break
        feature_map[feat_name]["cost_usd"] += float(trace.total_cost or 0)
        feature_map[feat_name]["task_count"] += 1

    total_cost = sum(v["cost_usd"] for v in feature_map.values())
    features = [
        FeatureBreakdownItem(
            feature=name,
            cost_usd=round(data["cost_usd"], 2),
            task_count=data["task_count"],
            pct_of_total=round(data["cost_usd"] / total_cost * 100, 1) if total_cost > 0 else 0.0,
        )
        for name, data in sorted(feature_map.items(), key=lambda x: x[1]["cost_usd"], reverse=True)
    ]

    return CostByFeatureResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        features=features,
    )

async def _compute_token_summary(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    from_dt: datetime,
    to_dt: datetime,
) -> TokenSummaryResponse:
    """Compute input/output token totals from the read model (fallback: Langfuse observations)."""
    if rmm.read_model_enabled():
        try:
            rm = await rmm.token_summary(project, feature, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model token-summary fell back to Langfuse: %s", exc)
    traces, truncated = await fetch_traces(client, project, feature, from_dt, to_dt)
    project_trace_ids: set[str] = {str(t.id) for t in traces}

    input_tokens = 0
    output_tokens = 0
    obs_seen = 0
    cursor: str | None = None
    _OBS_PAGE = 100
    _OBS_CAP = 1000

    while obs_seen < _OBS_CAP:
        try:
            result = await client.observations.get_many(
                type="GENERATION",
                from_start_time=from_dt,
                to_start_time=to_dt,
                fields="core,usage",
                limit=_OBS_PAGE,
                cursor=cursor,
            )
        except Exception:
            break

        for obs in result.data:
            trace_id = str(getattr(obs, "trace_id", "") or "")
            if trace_id not in project_trace_ids:
                continue
            usage = getattr(obs, "usage", None)
            inp = 0
            out = 0
            if usage:
                inp = int(getattr(usage, "input", None) or getattr(usage, "input_tokens", None) or 0)
                out = int(getattr(usage, "output", None) or getattr(usage, "output_tokens", None) or 0)
            input_tokens += inp
            output_tokens += out

        obs_seen += len(result.data)
        cursor = getattr(result.meta, "cursor", None)
        if not cursor or len(result.data) < _OBS_PAGE:
            break

    has_data = obs_seen > 0 or bool(project_trace_ids)
    total_tokens = (input_tokens + output_tokens) if has_data else None
    in_out_ratio = (output_tokens / input_tokens) if input_tokens > 0 else None

    return TokenSummaryResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_tokens=total_tokens,
        input_tokens=input_tokens if has_data else None,
        output_tokens=output_tokens if has_data else None,
        in_out_ratio=in_out_ratio,
        truncated=truncated,
    )

@router.get("/token-summary", response_model=TokenSummaryResponse)
async def get_token_summary(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> TokenSummaryResponse:
    """Total input/output token counts and in/out ratio for the project window.

    Fetches GENERATION observations in the time window, cross-references with
    project trace IDs to enforce project scoping, then sums input and output tokens.
    Capped at 1000 observations.

    in_out_ratio = output_tokens / input_tokens; null when input is 0.
    total_tokens / input_tokens / output_tokens are null when no observations exist.

    Serve-stale: returns cached row immediately when fresh (<24h); serves
    stale row and schedules a background refresh when aged (>=24h).
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    feat_key = feature or ""
    window = derive_window(from_dt, to_dt)

    payload, age = await get_cached(project, feat_key, "token-summary", window)

    if payload is not None and age is not None and age < CACHE_TTL_SECONDS:
        return TokenSummaryResponse(**payload)

    if payload is not None and age is not None and age >= CACHE_TTL_SECONDS:
        async def _refresh():
            await _defer_stale_refresh()
            try:
                resp = await _compute_token_summary(
                    client, project, feature, from_ts, to_ts, from_dt, to_dt
                )
                await upsert_cache(project, feat_key, "token-summary", window, resp.model_dump(mode="json"))
            except Exception as exc:
                logger.warning("bg refresh token-summary(%s/%s/%s): %s", project, feat_key, window, exc)

        _register_bg_task(asyncio.create_task(_refresh()))
        return TokenSummaryResponse(**payload)

    response = await _compute_token_summary(client, project, feature, from_ts, to_ts, from_dt, to_dt)
    await upsert_cache(project, feat_key, "token-summary", window, response.model_dump(mode="json"))
    return response
