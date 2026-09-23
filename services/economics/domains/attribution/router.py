"""Attribution and chargeback: who spent what, by team / feature / agent.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /attribution-breakdown/batch
  GET /attribution-breakdown
  GET /chargeback
  GET /attribution-trend
"""

from __future__ import annotations

import asyncio
import logging

from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from langfuse.api import AsyncLangfuseAPI

import compute_attribution as ca
import read_model_attribution
import read_model_metrics as rmm
from fetchers import fetch_tokens_for_tag, fetch_traces
from main import get_langfuse
from models.responses import (
    AttributionBreakdownResponse,
    AttributionTrendPoint,
    AttributionTrendResponse,
    BreakdownRow,
    ChargebackAgentRow,
    ChargebackFeatureRow,
    ChargebackResponse,
    ChargebackTeamRow,
    EnvSplitItem,
    HeatmapData,
    UnattributableRow,
)

from domains._shared import _SERVE_STALE_ERRORS, _batch_metric, _parse_ts, _prev_window, cached_metric


logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/attribution-breakdown/batch")
async def get_attribution_breakdown_batch(
    projects: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> dict:
    """Batched Tag Breakdown for several projects in one call (kills the dashboard's
    N-per-project fan-out). Each project's payload is the exact single-project
    ``/attribution-breakdown`` shape; failures are isolated to ``errors``."""
    async def _single(project: str):
        return await get_attribution_breakdown(
            project=project, from_ts=from_ts, to_ts=to_ts, client=client
        )

    return await _batch_metric(projects, from_ts, to_ts, _single)

@router.get("/attribution-breakdown", response_model=AttributionBreakdownResponse)
@cached_metric("attribution-breakdown", AttributionBreakdownResponse)
async def get_attribution_breakdown(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> AttributionBreakdownResponse:
    """Tag Breakdown tab: every break-down dimension + Team×Usecase heatmap.

    Single trace fetch for the current window powers all six dimensions and the
    heatmap; an equal-length prior window supplies month-over-month deltas.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    if rmm.read_model_enabled():
        try:
            rm = await read_model_attribution.attribution_breakdown(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # Serving pool is exhausted/contended (or Postgres itself is out of
            # slots). Do NOT fall through to the expensive Langfuse-direct
            # N+1 tag-value fan-out below — that's what previously turned a
            # transient DB hiccup into a Langfuse rate-limit storm. Propagate
            # so the outer @cached_metric wrapper can serve stale cache
            # instead (its designed degradation path for exactly this error).
            raise
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model attribution-breakdown fell back to Langfuse: %s", exc)
    prev_from, prev_to = _prev_window(from_dt, to_dt)

    (traces, truncated), (prev_traces, _) = await asyncio.gather(
        fetch_traces(client, project, None, from_dt, to_dt),
        fetch_traces(client, project, None, prev_from, prev_to),
    )

    total_cost = sum(ca.trace_cost(t) for t in traces)

    # First pass: build breakdown rows (avg_tokens_per_task starts at 0).
    dimensions: dict[str, list[BreakdownRow]] = {}
    tag_values_by_dim: dict[str, list[str]] = {}
    for dim in ca.DIMENSIONS:
        prev_spend = ca.spend_by_value(prev_traces, dim) if prev_traces else None
        rows = ca.breakdown_for_dimension(traces, dim, prev_spend, None)
        dimensions[dim] = [BreakdownRow(**r) for r in rows]
        tag_values_by_dim[dim] = [r["tag_value"] for r in rows if r["tag_value"] != "untagged"]

    # Second pass: fetch real token totals via Metrics V2 (one call per dim×value,
    # all concurrent). observations.get_many() strips usage; Metrics V2 does not.
    token_fetch_tasks = {
        (dim, value): fetch_tokens_for_tag(client, project, dim, value, from_dt, to_dt)
        for dim, values in tag_values_by_dim.items()
        for value in values
    }
    if token_fetch_tasks:
        keys = list(token_fetch_tasks.keys())
        results = await asyncio.gather(*token_fetch_tasks.values(), return_exceptions=True)
        for (dim, value), result in zip(keys, results):
            if not isinstance(result, int):
                continue
            for row in dimensions[dim]:
                if row.tag_value == value and row.task_count > 0:
                    row.avg_tokens_per_task = round(result / row.task_count, 1)
                    break

    hm = ca.heatmap(traces, "team", "usecase")

    return AttributionBreakdownResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_cost_usd=round(total_cost, 2),
        total_task_count=len(traces),
        dimensions=dimensions,
        heatmap=HeatmapData(**hm),
        truncated=truncated,
    )

@router.get("/chargeback", response_model=ChargebackResponse)
@cached_metric("chargeback", ChargebackResponse)
async def get_chargeback(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> ChargebackResponse:
    """Chargeback Dashboard tab (spend side): KPIs, drillable ledger,
    environment split, and unattributable-spend ledger.

    Budget / Used% / Variance are merged in the Next.js layer from the control
    plane. No Margin column (no revenue source in v1).
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    if rmm.read_model_enabled():
        try:
            rm = await read_model_attribution.chargeback(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model chargeback fell back to Langfuse: %s", exc)
    traces, truncated = await fetch_traces(client, project, None, from_dt, to_dt)

    total_spend = 0.0
    attributed_spend = 0.0
    # team -> feature -> agent aggregation
    team_agg: dict[str, dict] = defaultdict(
        lambda: {"cost": 0.0, "tasks": 0, "attr_tasks": 0, "features": defaultdict(
            lambda: {"cost": 0.0, "tasks": 0, "attr_tasks": 0, "agents": defaultdict(
                lambda: {"cost": 0.0, "tasks": 0, "attr_tasks": 0})})})
    env_agg: dict[str, float] = defaultdict(float)
    unattr_agg: dict[tuple, dict] = defaultdict(lambda: {"count": 0, "cost": 0.0})

    for tr in traces:
        tags = ca.trace_tags(tr)
        cost = ca.trace_cost(tr)
        total_spend += cost
        fully = ca.is_fully_attributed(tags)
        if fully:
            attributed_spend += cost

        team = ca.extract_tag(tags, "ae.team") or "untagged"
        feat = ca.extract_tag(tags, "ae.feature") or "untagged"
        agent = ca.extract_tag(tags, "ae.agent_name") or "unknown"
        env = ca.extract_tag(tags, "ae.environment") or "unknown"

        t = team_agg[team]
        t["cost"] += cost; t["tasks"] += 1; t["attr_tasks"] += 1 if fully else 0
        f = t["features"][feat]
        f["cost"] += cost; f["tasks"] += 1; f["attr_tasks"] += 1 if fully else 0
        a = f["agents"][agent]
        a["cost"] += cost; a["tasks"] += 1; a["attr_tasks"] += 1 if fully else 0

        env_agg[env] += cost

        if not fully:
            present = tuple(d for d in ca.CORE_ATTR_DIMENSIONS if ca.extract_tag(tags, ca.DIMENSIONS[d]) is not None)
            grp = unattr_agg[present]
            grp["count"] += 1
            grp["cost"] += cost

    def _attr_pct(d: dict) -> float:
        return round(100.0 * d["attr_tasks"] / d["tasks"], 1) if d["tasks"] > 0 else 0.0

    ledger: list[ChargebackTeamRow] = []
    for team, t in sorted(team_agg.items(), key=lambda x: x[1]["cost"], reverse=True):
        feat_rows: list[ChargebackFeatureRow] = []
        for feat, f in sorted(t["features"].items(), key=lambda x: x[1]["cost"], reverse=True):
            agent_rows = [
                ChargebackAgentRow(
                    agent_name=agent,
                    cost_usd=round(a["cost"], 6),
                    task_count=a["tasks"],
                    cost_per_task=round(a["cost"] / a["tasks"], 6) if a["tasks"] else 0.0,
                    attribution_pct=_attr_pct(a),
                )
                for agent, a in sorted(f["agents"].items(), key=lambda x: x[1]["cost"], reverse=True)
            ]
            feat_rows.append(ChargebackFeatureRow(
                feature=feat,
                cost_usd=round(f["cost"], 6),
                task_count=f["tasks"],
                cost_per_task=round(f["cost"] / f["tasks"], 6) if f["tasks"] else 0.0,
                attribution_pct=_attr_pct(f),
                agents=agent_rows,
            ))
        attr_pct = _attr_pct(t)
        ledger.append(ChargebackTeamRow(
            team=team,
            cost_usd=round(t["cost"], 6),
            task_count=t["tasks"],
            cost_per_task=round(t["cost"] / t["tasks"], 6) if t["tasks"] else 0.0,
            attribution_pct=attr_pct,
            status=ca.chargeback_status(attr_pct),
            features=feat_rows,
        ))

    teams_ready = sum(1 for r in ledger if r.status == "ready")
    env_split = [
        EnvSplitItem(
            environment=env,
            cost_usd=round(cost, 6),
            pct_of_total=round(cost / total_spend * 100, 1) if total_spend > 0 else 0.0,
        )
        for env, cost in sorted(env_agg.items(), key=lambda x: x[1], reverse=True)
    ]
    unattributable = [
        UnattributableRow(
            tags_present=[ca.DIMENSION_LABELS[d] for d in present],
            tags_missing=[ca.DIMENSION_LABELS[d] for d in ca.CORE_ATTR_DIMENSIONS if d not in present],
            call_count=grp["count"],
            est_cost_usd=round(grp["cost"], 6),
        )
        for present, grp in sorted(unattr_agg.items(), key=lambda x: x[1]["cost"], reverse=True)
    ]

    return ChargebackResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_spend_usd=round(total_spend, 6),
        attributed_spend_usd=round(attributed_spend, 6),
        unattributed_spend_usd=round(total_spend - attributed_spend, 6),
        attributed_pct=round(attributed_spend / total_spend * 100, 1) if total_spend > 0 else 0.0,
        teams_total=len(ledger),
        teams_chargeback_ready=teams_ready,
        ledger=ledger,
        environment_split=env_split,
        unattributable=unattributable,
        truncated=truncated,
    )

@router.get("/attribution-trend", response_model=AttributionTrendResponse)
@cached_metric("attribution-trend", AttributionTrendResponse)
async def get_attribution_trend(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> AttributionTrendResponse:
    """Attributed vs unattributed spend bucketed by calendar month.

    Frontend passes a multi-month window. Truncation at the 1000-trace cap is
    surfaced via `truncated`.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    if rmm.read_model_enabled():
        try:
            rm = await read_model_attribution.attribution_trend(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model attribution-trend fell back to Langfuse: %s", exc)
    traces, truncated = await fetch_traces(client, project, None, from_dt, to_dt)

    _MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    # Bucket by month when the window spans many months, else by day so that
    # short windows (the common case with concentrated traffic) still yield a
    # multi-point curve instead of a single dot.
    span_days = max((to_dt - from_dt).days, 1)
    by_month = span_days > 75

    buckets: dict[str, dict] = defaultdict(lambda: {"attr": 0.0, "unattr": 0.0})
    for tr in traces:
        ts = getattr(tr, "timestamp", None)
        if ts is None:
            continue
        key = f"{ts.year:04d}-{ts.month:02d}" if by_month else ts.date().isoformat()
        cost = ca.trace_cost(tr)
        if ca.is_fully_attributed(ca.trace_tags(tr)):
            buckets[key]["attr"] += cost
        else:
            buckets[key]["unattr"] += cost

    months: list[AttributionTrendPoint] = []
    for key in sorted(buckets.keys()):
        b = buckets[key]
        total = b["attr"] + b["unattr"]
        if by_month:
            label = _MONTHS[int(key[5:7]) - 1]
        else:
            label = f"{_MONTHS[int(key[5:7]) - 1]} {int(key[8:10])}"
        months.append(AttributionTrendPoint(
            month=key,
            label=label,
            attributed_usd=round(b["attr"], 6),
            unattributed_usd=round(b["unattr"], 6),
            attributed_pct=round(b["attr"] / total * 100, 1) if total > 0 else 0.0,
        ))

    return AttributionTrendResponse(project=project, months=months, truncated=truncated)
