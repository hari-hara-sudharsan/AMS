"""Postgres read-model query paths for the SESSION / TASK-level metric endpoints.

These functions answer five task-level endpoints (tail-risk, cost-per-outcome,
runaway-sessions, retry-sessions, agent-guardrail-coverage) directly from the
AEP-owned ``llm_call_facts`` table instead of paginating raw traces from the
Langfuse REST API. A *cleared* facts table therefore yields empty results
instead of stale Langfuse data.

Shared design contract (see module docstring in read_model_metrics.py)
----------------------------------------------------------------------
* ``llm_call_facts`` has ONE ROW PER LLM CALL. These endpoints operate at the
  TASK level (one Langfuse trace = one task = possibly many calls, and a
  trace's ``total_cost`` = SUM of the task's call costs). Calls are grouped into
  tasks with this exact key::

      task_key = COALESCE(NULLIF(request_tags->>'ae.task_id',''),
                          NULLIF(task_id,''),
                          source_request_id)

  Per task: cost = SUM(spend_usd); iterations = MAX(ae.iterations) (regex
  guarded); feature = MAX(NULLIF(feature,'')); agent = MAX(NULLIF(agent_name,''));
  ts = MIN(start_time). The task_key EQUALS the Langfuse trace_id, so it joins to
  ``langfuse_scores.trace_id``.
* Percentile PARITY: we never use Postgres ``percentile_cont`` (interpolation
  differs). Instead we SELECT the per-task cost list and reuse the existing
  Python ``compute._compute_percentiles`` so results are byte-identical to the
  Langfuse path.
* ``langfuse_scores`` is GLOBAL (not project scoped); we scope by joining to the
  project-scoped facts task_keys within the same half-open ``[from_dt, to_dt)``
  window.
* Return contract: return ``None`` ONLY when ``_session_maker()`` is ``None``
  (read model unavailable → caller falls back to Langfuse). A zero-row window is
  a legitimate answer returned as a valid EMPTY response, never ``None``.
* ``truncated`` is always ``False`` — the read model has no 1000-row cap.
"""
from __future__ import annotations

import logging

import sqlalchemy as sa

import ingest_checkpoint
import read_model_metrics as rmm
from compute import _compute_percentiles
from models.responses import (
    AgentCoverageItem,
    AgentGuardrailCoverageResponse,
    CostPerOutcomeResponse,
    CostPerSessionResponse,
    RetrySessionsResponse,
    RunawaySession,
    RunawaySessionsResponse,
    TailRiskResponse,
)

logger = logging.getLogger(__name__)


# task_key groups per-call fact rows into Langfuse-trace-equivalent tasks.
_TASK_KEY = (
    "COALESCE(NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)

# session_key groups per-call fact rows into NETWORK-RUN sessions. The SDK emits
# a shared session_id across all sub-agent tasks of one multi-agent network run
# (ae.task(session_id=...); ADK defaults to the invocation_id) — both as the
# metadata session_id (mirrored to the native column by the sync) and as an
# ae.session_id request tag (survives LiteLLM metadata handling, same rationale
# as ae.task_id). Fallback degrades to the task key so legacy rows (where
# session_id == task_id) behave as one-task sessions.
# MUST stay byte-for-byte equivalent (whitespace aside) to the index expression
# in control-plane migration 0021_session_grouping_index.py.
_SESSION_KEY = (
    "COALESCE(NULLIF(request_tags->>'ae.session_id',''), "
    "NULLIF(session_id,''), "
    "NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)

# MAX ae.iterations per task, regex-guarded so a non-numeric tag can't blow up ::int.
_ITER_EXPR = (
    "MAX(CASE WHEN request_tags->>'ae.iterations' ~ '^[0-9]+$' "
    "THEN (request_tags->>'ae.iterations')::int END)"
)

# MAX ae.retries per task — failure→re-attempt transitions stamped by the SDK
# (ae/_tool.py + ae/_instrument.py). Distinguishes true agent retry loops
# (error → self-correct → re-execute) from multi-step reasoning (retries=0).
_RETRY_EXPR = (
    "MAX(CASE WHEN request_tags->>'ae.retries' ~ '^[0-9]+$' "
    "THEN (request_tags->>'ae.retries')::int END)"
)

# MAX ae.tool_repeats per task — consecutive same-tool invocations (repeated
# tool-calling loop signal; stamped by the SDK only when > 0).
_TOOL_REPEAT_EXPR = (
    "MAX(CASE WHEN request_tags->>'ae.tool_repeats' ~ '^[0-9]+$' "
    "THEN (request_tags->>'ae.tool_repeats')::int END)"
)


def _per_task_sql(scope: str, *, with_breach: bool, with_meta: bool) -> str:  # checkpoint-exempt: window floored by _fetch_per_task (floor_dt)
    """Build the per-task CTE query.

    ``with_meta``   -> also select feature/agent/ts (needed for session rows).
    ``with_breach`` -> also select a per-task guardrail_breach EXISTS flag joined
                       to langfuse_scores within the same window, scoped to the
                       query's project (langfuse_scores is a cross-project mirror,
                       so a bare trace_id join could bleed another tenant's score).
    """
    meta_cols = (
        ",\n            MAX(NULLIF(feature, '')) AS feature,"
        "\n            MAX(NULLIF(agent_name, '')) AS agent_name,"
        "\n            MIN(start_time) AS ts"
        if with_meta else ""
    )
    breach_col = (
        ",\n           EXISTS(\n"
        "               SELECT 1 FROM langfuse_scores s\n"
        "               WHERE s.trace_id = pt.task_key\n"
        "                 AND s.project_key = :project\n"
        "                 AND s.name = 'guardrail_breach'\n"
        "                 AND s.timestamp >= :from_dt AND s.timestamp < :to_dt\n"
        "           ) AS breached"
        if with_breach else ""
    )
    return f"""
        WITH per_task AS (
            SELECT
                {_TASK_KEY} AS task_key,
                SUM(spend_usd) AS cost,
                {_ITER_EXPR} AS iterations,
                {_RETRY_EXPR} AS retries,
                {_TOOL_REPEAT_EXPR} AS tool_repeats{meta_cols}
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
            GROUP BY 1
        )
        SELECT pt.*{breach_col}
        FROM per_task pt
    """


def _iter_value(row) -> int | None:
    v = row["iterations"]
    return int(v) if v is not None else None


def _retry_value(row) -> int | None:
    # .get(): tolerate result sets predating the retries column (fakes/tests).
    v = row.get("retries")
    return int(v) if v is not None else None


def _tool_repeat_value(row) -> int | None:
    v = row.get("tool_repeats")
    return int(v) if v is not None else None


def _ts_str(value) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


async def _fetch_per_task(session, scope: str, params: dict, *, with_breach: bool, with_meta: bool):
    """Execute the per-task CTE, flooring the window start (``params['from_dt']``)
    to the ingestion checkpoint via :func:`ingest_checkpoint.floor_dt` so a cleared
    facts table never serves pre-cutoff data. Returns the mapped rows. Threads the
    caller's session (no extra session opened per call)."""
    params["from_dt"] = await ingest_checkpoint.floor_dt(session, params.get("from_dt"))
    result = await session.execute(
        sa.text(_per_task_sql(scope, with_breach=with_breach, with_meta=with_meta)),
        params,
    )
    return result.mappings().all()


async def tail_risk(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt, to_dt, tail_ratio_threshold: float = 10.0,
) -> TailRiskResponse | None:
    """AN-03 tail-risk from facts. Per-task cost percentiles + guardrail breaches.

    Mirrors ``compute.tail_risk`` exactly: p99/p50 ratio guard, tail_alert,
    p99_iterations (MAX ae.iterations per task -> p99 across tasks), note field.
    """
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        rows = await _fetch_per_task(session, scope, params, with_breach=True, with_meta=False)

    costs = [rmm._money(r["cost"]) for r in rows]
    pct = _compute_percentiles(costs)

    guardrail_breach_count = sum(1 for r in rows if r["breached"])
    guardrail_breached = guardrail_breach_count > 0

    p50, p99 = pct["p50"], pct["p99"]
    if p50 is not None and p50 > 0.0 and p99 is not None:
        tail_ratio = p99 / p50
    else:
        tail_ratio = None
    tail_alert = (
        (tail_ratio is not None and tail_ratio > tail_ratio_threshold)
        or guardrail_breached
    )

    # Match the loop-session table: report loop depth among tasks that actually
    # loop, rather than diluting the percentile with single-call tasks.
    iteration_counts = [
        i for i in (_iter_value(r) for r in rows)
        if i is not None and i > 1
    ]
    p99_iterations: int | None = None
    if iteration_counts:
        iter_pct = _compute_percentiles([float(i) for i in iteration_counts])
        if iter_pct["p99"] is not None:
            p99_iterations = int(iter_pct["p99"])

    # Match the retry-sessions endpoint and the table: this is the tail of
    # retrying tasks, not the percentile of all tasks padded with zeroes.
    retry_counts = [
        v for v in (_retry_value(r) for r in rows)
        if v is not None and v > 0
    ]
    p99_retries: int | None = None
    if retry_counts:
        retry_pct = _compute_percentiles([float(v) for v in retry_counts])
        if retry_pct["p99"] is not None:
            p99_retries = int(retry_pct["p99"])

    return TailRiskResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        p50_cost_usd=pct["p50"],
        p95_cost_usd=pct["p95"],
        p99_cost_usd=pct["p99"],
        max_cost_usd=pct["max"],
        tail_ratio=tail_ratio,
        p99_iterations=p99_iterations,
        p99_retries=p99_retries,
        tail_alert=tail_alert,
        guardrail_alert=guardrail_breached,
        tail_ratio_threshold=tail_ratio_threshold,
        task_count=len(rows),
        guardrail_breach_count=guardrail_breach_count,
        truncated=False,
        note=None if iteration_counts else (
            "p99_iterations unavailable: ae.iterations tag not found in traces "
            "(re-run demo with updated SDK)"
        ),
    )


async def per_task_costs(
    project: str, feature: str | None, from_dt, to_dt,
) -> dict[str, float] | None:
    """Return ``{task_key: task_cost}`` for the project window, or None if no DB.

    Provided so a caller may combine outcome sets in Python. The endpoint handler
    uses ``cost_per_outcome_from_mirror`` instead, which does the same grouping.
    """
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        rows = await _fetch_per_task(session, scope, params, with_breach=False, with_meta=False)
    return {r["task_key"]: rmm._money(r["cost"]) for r in rows}


async def cost_per_session(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt, to_dt,
) -> CostPerSessionResponse | None:
    """Cost per network-run SESSION from facts, or None if the read model is unavailable.

    Groups per-call rows by ``_SESSION_KEY`` (shared session_id across a
    multi-agent network run's tasks), then aggregates:
    cost_per_session = SUM(spend_usd) / COUNT(DISTINCT session_key).
    task_count counts distinct tasks so avg_tasks_per_session reveals network
    fan-out (1.0 == single-agent traffic / legacy rows).
    """
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    sql = f"""
        WITH per_session AS (
            SELECT
                {_SESSION_KEY} AS session_key,
                SUM(spend_usd) AS cost,
                COUNT(DISTINCT {_TASK_KEY}) AS task_count
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
            GROUP BY 1
        )
        SELECT COUNT(*) AS session_count,
               COALESCE(SUM(cost), 0) AS total_cost,
               COALESCE(SUM(task_count), 0) AS task_count
        FROM per_session
    """
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, params.get("from_dt"))
        result = await session.execute(sa.text(sql), params)
        row = result.mappings().one()

    session_count = int(row["session_count"] or 0)
    total_cost = rmm._money(row["total_cost"])
    task_count = int(row["task_count"] or 0)

    return CostPerSessionResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        cost_per_session_usd=(total_cost / session_count) if session_count > 0 else None,
        total_cost_usd=total_cost,
        session_count=session_count,
        task_count=task_count,
        avg_tasks_per_session=(round(task_count / session_count, 2)) if session_count > 0 else None,
        truncated=False,
        note=None,
    )


async def cost_per_outcome_from_mirror(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt, to_dt, outcome_trace_ids: set[str], outcome_threshold: float,
) -> CostPerOutcomeResponse | None:
    """AN-02 cost-per-outcome from facts.

    ``outcome_trace_ids`` is the caller-resolved set of task_keys (== trace_ids)
    with a passing outcome score. Sums per-task cost for tasks in that set.
    Matches ``compute.cost_per_outcome``: null + "no outcome scores in window"
    note when the set is empty.
    """
    maker = rmm._session_maker()
    if maker is None:
        return None

    if not outcome_trace_ids:
        # Match compute.cost_per_outcome: short-circuit without touching per-task cost.
        return CostPerOutcomeResponse(
            project=project,
            feature=feature or "all",
            window_from=from_ts,
            window_to=to_ts,
            cost_per_outcome_usd=None,
            outcome_threshold=outcome_threshold,
            successful_task_count=0,
            total_cost_usd_successful=0.0,
            truncated=False,
            note="no outcome scores in window",
        )

    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        rows = await _fetch_per_task(session, scope, params, with_breach=False, with_meta=False)

    successful = [rmm._money(r["cost"]) for r in rows if r["task_key"] in outcome_trace_ids]
    total_cost = sum(successful)
    count = len(successful)

    return CostPerOutcomeResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        cost_per_outcome_usd=(total_cost / count) if count > 0 else None,
        outcome_threshold=outcome_threshold,
        successful_task_count=count,
        total_cost_usd_successful=total_cost,
        truncated=False,
        note=None,
    )


async def runaway_sessions(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt, to_dt, limit: int = 20,
) -> RunawaySessionsResponse | None:
    """Tasks with cost above the per-task P95 threshold, sorted by cost desc."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        rows = await _fetch_per_task(session, scope, params, with_breach=True, with_meta=True)

    costs = [rmm._money(r["cost"]) for r in rows]
    pct = _compute_percentiles(costs)
    p95_threshold = pct["p95"]
    p50_baseline = pct["p50"]
    max_cost = max(costs) if costs else None
    threshold = p95_threshold or 0.0

    runaway: list[RunawaySession] = []
    for r in rows:
        cost = rmm._money(r["cost"])
        if cost <= threshold:
            continue
        runaway.append(RunawaySession(
            trace_id=str(r["task_key"]),
            name=str(r["task_key"])[:12],
            cost_usd=round(cost, 2),
            timestamp=_ts_str(r["ts"]),
            feature=r["feature"],
            agent_name=r["agent_name"],
            guardrail_breached=bool(r["breached"]),
            iterations=_iter_value(r),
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
        truncated=False,
    )


async def retry_sessions(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt, to_dt, limit: int = 200,
) -> RetrySessionsResponse | None:
    """Tasks in an agent retry loop, sorted by cost desc.

    Primary signal: ae.retries > 0 (failure→re-attempt transitions stamped by the
    SDK — true retry loops). Backward compat: tasks from older SDKs without the
    ae.retries tag fall back to the legacy heuristic ae.iterations > 1."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        rows = await _fetch_per_task(session, scope, params, with_breach=True, with_meta=True)

    retries_list: list[RunawaySession] = []
    for r in rows:
        iterations = _iter_value(r)
        retry_count = _retry_value(r)
        tool_repeats = _tool_repeat_value(r)
        if retry_count is not None:
            # New SDK: failure-driven re-attempts OR repeated-tool-call loops.
            if retry_count <= 0 and not (tool_repeats or 0) > 0:
                continue
        elif iterations is None or iterations <= 1:
            # Legacy traces (no ae.retries tag): fall back to iterations > 1.
            continue
        cost = rmm._money(r["cost"])
        retries_list.append(RunawaySession(
            trace_id=str(r["task_key"]),
            name=str(r["task_key"])[:12],
            cost_usd=round(cost, 2),
            timestamp=_ts_str(r["ts"]),
            feature=r["feature"],
            agent_name=r["agent_name"],
            guardrail_breached=bool(r["breached"]),
            iterations=iterations,
            retries=retry_count,
            tool_repeats=tool_repeats,
        ))
    retries_list.sort(key=lambda s: s.cost_usd, reverse=True)

    return RetrySessionsResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        sessions=retries_list[:limit],
        total_retry_sessions=len(retries_list),
        truncated=False,
    )


async def agent_guardrail_coverage(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt, to_dt,
) -> AgentGuardrailCoverageResponse | None:
    """Per-agent guardrail breach rates. agent_name defaults to 'unknown'."""
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        rows = await _fetch_per_task(session, scope, params, with_breach=True, with_meta=True)

    agent_map: dict[str, dict] = {}
    for r in rows:
        agent = r["agent_name"] or "unknown"
        data = agent_map.setdefault(agent, {"task_count": 0, "cost_usd": 0.0, "breach_count": 0})
        data["task_count"] += 1
        data["cost_usd"] += rmm._money(r["cost"])
        if r["breached"]:
            data["breach_count"] += 1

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
        truncated=False,
    )
