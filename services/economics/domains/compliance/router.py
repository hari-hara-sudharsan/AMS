"""Governance: tag compliance, guardrail coverage and the agent gate.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /tag-compliance
  GET /agent-guardrail-coverage
  GET /compliance/batch
  GET /compliance
  GET /agent-gate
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
import read_model_sessions
from fetchers import fetch_guardrail_breaches, fetch_traces
from main import get_langfuse
from models.responses import (
    AgentComplianceItem,
    AgentCoverageItem,
    AgentGateItem,
    AgentGateResponse,
    AgentGuardrailCoverageResponse,
    ComplianceDimensionItem,
    ComplianceResponse,
    ComplianceTrendPoint,
    EnvSpendItem,
    TagComplianceResponse,
    TeamSpendItem,
)

from domains._shared import _SERVE_STALE_ERRORS, _batch_metric, _parse_ts, _prev_window, cached_metric


logger = logging.getLogger(__name__)
router = APIRouter()

def _extract_tag(tags: list, prefix: str) -> str | None:
    """Extract value from 'prefix:value' tag. Returns None if absent."""
    full_prefix = f"{prefix}:"
    for tag in tags:
        if isinstance(tag, str) and tag.startswith(full_prefix):
            return tag[len(full_prefix):]
    return None

@router.get("/tag-compliance", response_model=TagComplianceResponse)
@cached_metric("tag-compliance", TagComplianceResponse)
async def get_tag_compliance(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> TagComplianceResponse:
    """Attribution: tag compliance audit, dark spend, and breakdown by team/agent/env.

    tagged = trace has ae.feature tag (any value).
    dark_spend = cost from traces that are missing ae.feature tag.
    by_team / by_agent / by_environment derived from ae.* tags on each trace.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await rmm.tag_compliance(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model tag-compliance fell back to Langfuse: %s", exc)

    traces, truncated = await fetch_traces(client, project, None, from_dt, to_dt)

    total_cost = 0.0
    tagged_count = 0
    tagged_cost = 0.0

    team_map: dict[str, dict] = defaultdict(lambda: {"cost_usd": 0.0, "task_count": 0, "tagged_count": 0})
    agent_map: dict[str, dict] = defaultdict(lambda: {"cost_usd": 0.0, "task_count": 0, "tagged_count": 0})
    env_map: dict[str, dict] = defaultdict(lambda: {"cost_usd": 0.0, "task_count": 0})

    for trace in traces:
        tags = getattr(trace, "tags", None) or []
        cost = float(trace.total_cost or 0)

        feat = _extract_tag(tags, "ae.feature")
        team = _extract_tag(tags, "ae.team") or "default"
        agent = _extract_tag(tags, "ae.agent_name") or "unknown"
        env = _extract_tag(tags, "ae.environment") or "unknown"
        is_tagged = feat is not None

        total_cost += cost
        if is_tagged:
            tagged_count += 1
            tagged_cost += cost

        team_map[team]["cost_usd"] += cost
        team_map[team]["task_count"] += 1
        if is_tagged:
            team_map[team]["tagged_count"] += 1

        agent_map[agent]["cost_usd"] += cost
        agent_map[agent]["task_count"] += 1
        if is_tagged:
            agent_map[agent]["tagged_count"] += 1

        env_map[env]["cost_usd"] += cost
        env_map[env]["task_count"] += 1

    total_count = len(traces)
    untagged_count = total_count - tagged_count
    dark_spend = total_cost - tagged_cost
    tagged_pct = round(100.0 * tagged_count / total_count, 1) if total_count > 0 else 0.0
    dark_spend_pct = round(100.0 * dark_spend / total_cost, 1) if total_cost > 0 else 0.0

    by_team = [
        TeamSpendItem(
            team=team,
            cost_usd=round(data["cost_usd"], 2),
            task_count=data["task_count"],
            pct_of_total=round(data["cost_usd"] / total_cost * 100, 1) if total_cost > 0 else 0.0,
            tagged_pct=round(100.0 * data["tagged_count"] / data["task_count"], 1) if data["task_count"] > 0 else 0.0,
        )
        for team, data in sorted(team_map.items(), key=lambda x: x[1]["cost_usd"], reverse=True)
    ]

    by_agent = [
        AgentComplianceItem(
            agent_name=agent,
            task_count=data["task_count"],
            cost_usd=round(data["cost_usd"], 2),
            tagged_pct=round(100.0 * data["tagged_count"] / data["task_count"], 1) if data["task_count"] > 0 else 0.0,
        )
        for agent, data in sorted(agent_map.items(), key=lambda x: x[1]["cost_usd"], reverse=True)
    ]

    by_environment = [
        EnvSpendItem(
            environment=env,
            cost_usd=round(data["cost_usd"], 2),
            task_count=data["task_count"],
            pct_of_total=round(data["cost_usd"] / total_cost * 100, 1) if total_cost > 0 else 0.0,
        )
        for env, data in sorted(env_map.items(), key=lambda x: x[1]["cost_usd"], reverse=True)
    ]

    return TagComplianceResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_task_count=total_count,
        tagged_task_count=tagged_count,
        untagged_task_count=untagged_count,
        tagged_pct=tagged_pct,
        untagged_pct=round(100.0 - tagged_pct, 1),
        total_cost_usd=round(total_cost, 2),
        tagged_cost_usd=round(tagged_cost, 2),
        dark_spend_usd=round(dark_spend, 2),
        dark_spend_pct=dark_spend_pct,
        by_team=by_team,
        by_agent=by_agent,
        by_environment=by_environment,
        truncated=truncated,
    )

@router.get("/agent-guardrail-coverage", response_model=AgentGuardrailCoverageResponse)
@cached_metric("agent-guardrail-coverage", AgentGuardrailCoverageResponse)
async def get_agent_guardrail_coverage(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> AgentGuardrailCoverageResponse:
    """Per-agent guardrail breach rates derived from trace tags + guardrail scores.

    agent_name extracted from ae.agent_name tag; falls back to 'unknown'.
    risk_level: HIGH (breach_rate >= 10%), MEDIUM (> 0%), LOW (0%).
    coverage_pct: percentage of agents with zero breaches.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    if rmm.read_model_enabled():
        try:
            rm = await read_model_sessions.agent_guardrail_coverage(
                project, feature, from_ts, to_ts, from_dt, to_dt
            )
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model agent-guardrail-coverage fell back to Langfuse: %s", exc)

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

    agent_map: dict[str, dict] = defaultdict(lambda: {"task_count": 0, "cost_usd": 0.0, "breach_count": 0})
    for trace in traces:
        tags = getattr(trace, "tags", None) or []
        agent = next(
            (t[len("ae.agent_name:"):] for t in tags if isinstance(t, str) and t.startswith("ae.agent_name:")),
            "unknown",
        )
        cost = float(trace.total_cost or 0)
        agent_map[agent]["task_count"] += 1
        agent_map[agent]["cost_usd"] += cost
        if trace.id in project_breach_ids:
            agent_map[agent]["breach_count"] += 1

    agents: list[AgentCoverageItem] = []
    for agent_name, data in sorted(agent_map.items(), key=lambda x: x[1]["cost_usd"], reverse=True):
        task_count = data["task_count"]
        breach_count = data["breach_count"]
        breach_rate = round(100.0 * breach_count / task_count, 1) if task_count > 0 else 0.0
        risk = "HIGH" if breach_rate >= 10.0 else ("MEDIUM" if breach_rate > 0.0 else "LOW")
        agents.append(AgentCoverageItem(
            agent_name=agent_name,
            task_count=task_count,
            cost_usd=round(data["cost_usd"], 2),
            guardrail_breach_count=breach_count,
            breach_rate_pct=breach_rate,
            risk_level=risk,
        ))

    agents_with_breaches = sum(1 for a in agents if a.guardrail_breach_count > 0)
    coverage_pct = (
        round(100.0 * (len(agents) - agents_with_breaches) / len(agents), 1)
        if agents else 0.0
    )

    return AgentGuardrailCoverageResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        agents=agents,
        total_agents=len(agents),
        agents_with_breaches=agents_with_breaches,
        coverage_pct=coverage_pct,
        truncated=truncated,
    )

@router.get("/compliance/batch")
async def get_compliance_batch(
    projects: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> dict:
    """Batched Tag Compliance for several projects in one call. Each project's
    payload is the exact single-project ``/compliance`` shape; failures are
    isolated to ``errors`` (partial success)."""
    async def _single(project: str):
        return await get_compliance(
            project=project, from_ts=from_ts, to_ts=to_ts, client=client
        )

    return await _batch_metric(projects, from_ts, to_ts, _single)

@router.get("/compliance", response_model=ComplianceResponse)
@cached_metric("compliance", ComplianceResponse)
async def get_compliance(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> ComplianceResponse:
    """Tag Compliance tab: per-dimension coverage (+ delta vs prior window) and
    a coverage trend bucketed across the selected window."""
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    if rmm.read_model_enabled():
        try:
            rm = await read_model_attribution.compliance(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model compliance fell back to Langfuse: %s", exc)
    prev_from, prev_to = _prev_window(from_dt, to_dt)

    (traces, truncated), (prev_traces, _) = await asyncio.gather(
        fetch_traces(client, project, None, from_dt, to_dt),
        fetch_traces(client, project, None, prev_from, prev_to),
    )

    def _coverage(trs: list, dim: str) -> tuple[float, float]:
        """Return (coverage_pct, missing_cost) for one dimension."""
        prefix = ca.DIMENSIONS[dim]
        total = len(trs)
        if total == 0:
            return 0.0, 0.0
        tagged = 0
        missing_cost = 0.0
        for tr in trs:
            if ca.extract_tag(ca.trace_tags(tr), prefix) is not None:
                tagged += 1
            else:
                missing_cost += ca.trace_cost(tr)
        return round(100.0 * tagged / total, 1), round(missing_cost, 6)

    dimensions: list[ComplianceDimensionItem] = []
    for dim in ca.COMPLIANCE_DIMENSIONS:
        cov, missing_cost = _coverage(traces, dim)
        prev_cov, _ = _coverage(prev_traces, dim) if prev_traces else (None, 0.0)
        delta = round(cov - prev_cov, 1) if prev_cov is not None and prev_traces else None
        dimensions.append(ComplianceDimensionItem(
            dimension=dim,
            coverage_pct=cov,
            miss_pct=round(100.0 - cov, 1),
            delta_pp=delta,
            dollar_impact_usd=missing_cost,
        ))

    # Coverage trend: bucket the window into ~10 equal time slices.
    _BUCKETS = 10
    span = (to_dt - from_dt) / _BUCKETS if to_dt > from_dt else None
    trend: list[ComplianceTrendPoint] = []
    if span is not None:
        slices: list[list] = [[] for _ in range(_BUCKETS)]
        for tr in traces:
            ts = getattr(tr, "timestamp", None)
            if ts is None:
                continue
            idx = min(int((ts - from_dt) / span), _BUCKETS - 1) if span.total_seconds() else 0
            if 0 <= idx < _BUCKETS:
                slices[idx].append(tr)
        for i, sl in enumerate(slices):
            if not sl:
                continue
            bucket_end = from_dt + span * (i + 1)
            coverage = {dim: _coverage(sl, dim)[0] for dim in ca.COMPLIANCE_DIMENSIONS}
            trend.append(ComplianceTrendPoint(date=bucket_end.date().isoformat(), coverage=coverage))

    return ComplianceResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_task_count=len(traces),
        dimensions=dimensions,
        trend=trend,
        truncated=truncated,
    )

@router.get("/agent-gate", response_model=AgentGateResponse)
@cached_metric("agent-gate", AgentGateResponse)
async def get_agent_gate(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> AgentGateResponse:
    """Agents observed in the window and whether they carry the full tag set.

    missing_tags lists the attribution dimensions absent on a majority of the
    agent's traces. Deploy date / budget-cap enrichment is merged in the
    Next.js layer from the control plane.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    if rmm.read_model_enabled():
        try:
            rm = await read_model_attribution.agent_gate(project, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model agent-gate fell back to Langfuse: %s", exc)
    traces, truncated = await fetch_traces(client, project, None, from_dt, to_dt)

    agent_agg: dict[str, dict] = defaultdict(
        lambda: {"cost": 0.0, "tasks": 0, "projects": defaultdict(int), "teams": defaultdict(int),
                 "missing_counts": defaultdict(int)})
    for tr in traces:
        tags = ca.trace_tags(tr)
        agent = ca.extract_tag(tags, "ae.agent_name")
        if agent is None:
            agent = "(no agent_name)"
        d = agent_agg[agent]
        d["cost"] += ca.trace_cost(tr)
        d["tasks"] += 1
        project_key = ca.extract_tag(tags, "ae.project")
        if project_key:
            d["projects"][project_key] += 1
        team = ca.extract_tag(tags, "ae.team")
        if team:
            d["teams"][team] += 1
        for miss in ca.missing_attr_dimensions(tags):
            d["missing_counts"][miss] += 1

    agents: list[AgentGateItem] = []
    for agent, d in sorted(agent_agg.items(), key=lambda x: x[1]["cost"], reverse=True):
        tasks = d["tasks"]
        # A dimension is "missing" for the agent if absent on >50% of its traces.
        missing = sorted(
            ca.DIMENSION_LABELS[dim]
            for dim, cnt in d["missing_counts"].items()
            if cnt > tasks / 2
        )
        team = max(d["teams"].items(), key=lambda x: x[1])[0] if d["teams"] else None
        project_key = max(d["projects"].items(), key=lambda x: x[1])[0] if d["projects"] else None
        agents.append(AgentGateItem(
            agent_name=agent,
            project_key=project_key,
            team=team,
            task_count=tasks,
            cost_usd=round(d["cost"], 6),
            compliant=len(missing) == 0,
            missing_tags=missing,
        ))

    non_compliant = sum(1 for a in agents if not a.compliant)
    return AgentGateResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        agents=agents,
        total=len(agents),
        non_compliant=non_compliant,
        truncated=truncated,
    )
