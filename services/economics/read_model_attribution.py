"""Postgres read-model query paths for the ATTRIBUTION metric endpoints.

Replaces live-Langfuse computation for five attribution endpoints
(attribution-breakdown, chargeback, attribution-trend, compliance, agent-gate)
with queries against the AEP-owned ``llm_call_facts`` table, so a *cleared*
facts table yields empty results instead of stale Langfuse data.

Parity strategy
---------------
``llm_call_facts`` has ONE ROW PER LLM CALL, but these endpoints count/aggregate
at the TASK level (one Langfuse trace = one task = possibly many calls). We first
collapse calls into tasks with the shared task key::

    task_key = COALESCE(NULLIF(request_tags->>'ae.task_id',''),
                        NULLIF(task_id,''), source_request_id)

taking SUM(spend_usd) as the task cost, SUM(total_tokens) as task tokens,
MIN(start_time) as the task timestamp, and the (task-consistent) attribution
COLUMNS team/feature/environment/agent_name/usecase/user_segment.

Each task row is then wrapped in a light ``_TaskShim`` that exposes the exact
attributes the pure ``compute_attribution`` helpers read off a Langfuse trace
(``.id``/``.total_cost``/``.total_tokens``/``.timestamp``/``.tags``). We reuse the
IDENTICAL aggregation code the Langfuse handlers use, so the mirror path is
byte-for-byte equivalent to the live path.

Return contract: ``None`` ONLY when ``_session_maker()`` is ``None`` (read model
unavailable → caller falls back to Langfuse). A zero-row window is a legitimate
answer returned as a valid EMPTY response, never ``None``. ``truncated`` is always
``False`` (no 1000-row cap).
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime

import sqlalchemy as sa

import compute_attribution as ca
import ingest_checkpoint
import read_model_metrics as rmm
from models.responses import (
    AgentGateItem,
    AgentGateResponse,
    AttributionBreakdownResponse,
    AttributionTrendPoint,
    AttributionTrendResponse,
    BreakdownRow,
    ChargebackAgentRow,
    ChargebackFeatureRow,
    ChargebackResponse,
    ChargebackTeamRow,
    ComplianceDimensionItem,
    ComplianceResponse,
    ComplianceTrendPoint,
    EnvSplitItem,
    HeatmapData,
    UnattributableRow,
)

logger = logging.getLogger(__name__)

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# The six attribution dimensions are real llm_call_facts columns (migration 0010);
# the column name equals the compute_attribution dimension key.
_DIM_COLS = tuple(ca.DIMENSIONS.keys())  # team, feature, environment, user_segment, agent_name, usecase

_TASK_KEY = (
    "COALESCE(NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)


def _per_task_sql(scope: str) -> str:  # checkpoint-exempt: window floored by _fetch_shims (floor_dt)
    dim_selects = ",\n            ".join(
        f"MAX(NULLIF({col}, '')) AS {col}" for col in _DIM_COLS
    )
    return f"""
        SELECT
            {_TASK_KEY} AS task_key,
            SUM(spend_usd) AS cost,
            SUM(total_tokens) AS tokens,
            MIN(start_time) AS ts,
            MAX(NULLIF(project_key, '')) AS project_key,
            {dim_selects}
        FROM llm_call_facts
        WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
          AND {rmm._COMPLETED_CALL_SQL}
        GROUP BY 1
    """


class _TaskShim:
    """Trace-shaped view over one aggregated task row, so the pure
    compute_attribution helpers (which read .tags/.total_cost/etc off a Langfuse
    trace) work unchanged and guarantee parity with the live path."""

    __slots__ = ("id", "total_cost", "total_tokens", "timestamp", "tags")

    def __init__(self, row) -> None:
        self.id = str(row["task_key"])
        self.total_cost = float(row["cost"] or 0)
        self.total_tokens = int(row["tokens"] or 0)
        self.timestamp = row["ts"]
        # Synthesize ae.<dim>:<value> tags ONLY for populated columns, mirroring
        # how a real trace carries the baggage tags.
        self.tags = [
            f"{ca.DIMENSIONS[dim]}:{row[dim]}"
            for dim in _DIM_COLS
            if row[dim]
        ]
        # project_key is the ingestion scope even when the raw request omitted
        # ae.project. Include it so aggregate compliance can still identify the
        # owning project for a row that needs tag remediation.
        if row.get("project_key"):
            self.tags.append(f"ae.project:{row['project_key']}")


async def _fetch_shims(session, scope: str, params: dict, from_dt, to_dt) -> list[_TaskShim]:
    # Floor the window start to the ingestion checkpoint so a cleared facts table
    # (or an advanced cutoff) never resurfaces pre-cutoff data. Applies to BOTH the
    # current and previous-window fetches, which all route through here.
    from_dt = await ingest_checkpoint.floor_dt(session, from_dt)
    q = {**params, "from_dt": from_dt, "to_dt": to_dt}
    rows = (await session.execute(sa.text(_per_task_sql(scope)), q)).mappings().all()
    return [_TaskShim(r) for r in rows]


def _prev_window(from_dt: datetime, to_dt: datetime) -> tuple[datetime, datetime]:
    length = to_dt - from_dt
    return from_dt - length, from_dt


async def attribution_breakdown(
    project: str, from_ts: str, to_ts: str, from_dt, to_dt,
) -> AttributionBreakdownResponse | None:
    """Tag Breakdown tab: all six dimensions + Team×Usecase heatmap + MoM."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, None)  # attribution is project-wide (no feature filter)
    prev_from, prev_to = _prev_window(from_dt, to_dt)
    async with maker() as session:
        traces = await _fetch_shims(session, scope, params, from_dt, to_dt)
        prev_traces = await _fetch_shims(session, scope, params, prev_from, prev_to)

    total_cost = sum(ca.trace_cost(t) for t in traces)
    # facts carry real per-task tokens, so avg_tokens_per_task comes straight from
    # the mirror (no second Metrics-V2 fetch like the Langfuse path needs).
    tokens_by_id = {t.id: t.total_tokens for t in traces}

    dimensions: dict[str, list[BreakdownRow]] = {}
    for dim in ca.DIMENSIONS:
        prev_spend = ca.spend_by_value(prev_traces, dim) if prev_traces else None
        rows = ca.breakdown_for_dimension(traces, dim, prev_spend, tokens_by_id)
        dimensions[dim] = [BreakdownRow(**r) for r in rows]

    hm = ca.heatmap(traces, "team", "usecase")

    return AttributionBreakdownResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_cost_usd=total_cost,
        total_task_count=len(traces),
        dimensions=dimensions,
        heatmap=HeatmapData(**hm),
        truncated=False,
    )


async def chargeback(
    project: str, from_ts: str, to_ts: str, from_dt, to_dt,
) -> ChargebackResponse | None:
    """Chargeback ledger (team→feature→agent), env split, unattributable ledger."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, None)
    async with maker() as session:
        traces = await _fetch_shims(session, scope, params, from_dt, to_dt)

    total_spend = 0.0
    attributed_spend = 0.0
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
        total_spend_usd=total_spend,
        attributed_spend_usd=attributed_spend,
        unattributed_spend_usd=total_spend - attributed_spend,
        attributed_pct=round(attributed_spend / total_spend * 100, 1) if total_spend > 0 else 0.0,
        teams_total=len(ledger),
        teams_chargeback_ready=teams_ready,
        ledger=ledger,
        environment_split=env_split,
        unattributable=unattributable,
        truncated=False,
    )


async def attribution_trend(
    project: str, from_ts: str, to_ts: str, from_dt, to_dt,
) -> AttributionTrendResponse | None:
    """Attributed vs unattributed spend bucketed by month (or day for short spans)."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, None)
    async with maker() as session:
        traces = await _fetch_shims(session, scope, params, from_dt, to_dt)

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

    return AttributionTrendResponse(project=project, months=months, truncated=False)


async def compliance(
    project: str, from_ts: str, to_ts: str, from_dt, to_dt,
) -> ComplianceResponse | None:
    """Per-dimension tag coverage (+ delta vs prior window) and a coverage trend."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, None)
    prev_from, prev_to = _prev_window(from_dt, to_dt)
    async with maker() as session:
        traces = await _fetch_shims(session, scope, params, from_dt, to_dt)
        prev_traces = await _fetch_shims(session, scope, params, prev_from, prev_to)

    def _coverage(trs: list, dim: str) -> tuple[float, float]:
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
        truncated=False,
    )


async def agent_gate(
    project: str, from_ts: str, to_ts: str, from_dt, to_dt,
) -> AgentGateResponse | None:
    """Agents observed in the window and whether they carry the full tag set."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, None)
    async with maker() as session:
        traces = await _fetch_shims(session, scope, params, from_dt, to_dt)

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
        truncated=False,
    )
