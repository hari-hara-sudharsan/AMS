"""Agent ROI: the LLM-estimated human baseline and its refresh worker endpoints.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /agent-roi
  POST /agent-roi/refresh
  GET /agent-roi/refresh-status
  GET /agent-roi/{agent_name}
"""

from __future__ import annotations

import logging

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

import database
from agent_roi import ROIInputs, calculate_roi
from models.responses import AgentROIItem, AgentROIResponse

from domains._shared import _parse_ts, cached_metric


logger = logging.getLogger(__name__)
router = APIRouter()

_roi_refresh_status = {"status": "idle", "last_started_at": None}

_roi_refresh_task_running = False

@router.get("/agent-roi", response_model=AgentROIResponse)
@cached_metric("agent-roi-v2", AgentROIResponse)
async def get_agent_roi(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
) -> AgentROIResponse:
    """Return the auditable per-agent ROI read model.

    Until the scheduled LLM judge has supplied a baseline, rows remain visible
    with ``insufficient_evidence`` and no headline ROI.
    """
    from_dt, to_dt = _parse_ts(from_ts, "from"), _parse_ts(to_ts, "to")
    # This is a user-facing read. Keep it on the serving pool so it benefits
    # from warmed connections rather than waiting on background-worker capacity.
    maker = database.get_session_maker() or (database.create_engine() and database.get_session_maker())
    if maker is None:
        raise HTTPException(status_code=503, detail="Postgres read model unavailable")
    project_clause = "" if project == "all" else "AND f.project_key = :project"
    async with maker() as session:
        rows = (await session.execute(__import__("sqlalchemy").text("""
            WITH fact_rollup AS (
                SELECT f.project_key,
                       COALESCE(NULLIF(f.agent_name,''), 'unattributed') AS agent_name,
                       COALESCE(NULLIF(f.feature,''), 'untagged') AS feature,
                       COUNT(DISTINCT COALESCE(NULLIF(request_tags->>'ae.task_id',''), NULLIF(task_id,''), source_request_id)) AS tasks,
                       COALESCE(SUM(f.spend_usd), 0) AS spend
                FROM llm_call_facts f
                WHERE f.start_time >= :from_dt AND f.start_time < :to_dt
                  {project_clause}
                  AND COALESCE(f.status, 'success') <> 'failure'
                GROUP BY f.project_key, 2, 3
            )
            SELECT r.project_key,
                   r.agent_name,
                   r.feature,
                   r.tasks,
                   r.spend,
                   a.roi_status, a.roi_human_minutes_per_task, a.roi_market_hourly_rate,
                   a.roi_market_currency, a.roi_human_role, a.roi_geography, a.roi_confidence,
                   (array_agg(a.roi_evidence))[1] AS roi_evidence
            FROM fact_rollup r
            LEFT JOIN projects p ON p.key = r.project_key
            LEFT JOIN agents a ON a.project_id = p.id AND a.name = r.agent_name
            GROUP BY r.project_key, r.agent_name, r.feature, r.tasks, r.spend,
                     a.roi_status, a.roi_human_minutes_per_task, a.roi_market_hourly_rate,
                     a.roi_market_currency, a.roi_human_role, a.roi_geography, a.roi_confidence
            ORDER BY r.spend DESC
        """.format(project_clause=project_clause)), {"project": project, "from_dt": from_dt, "to_dt": to_dt})).mappings().all()

        # Auto-register agents seen in trace data but missing from the `agents`
        # table (roi_status IS NULL here because the LEFT JOIN found no row).
        # Without this they'd show "pending" in the API forever -- there'd be
        # no `agents` row for roi_worker_loop to ever claim and evaluate.
        # "unattributed" is a synthetic fallback name, not a real agent -- skip it.
        unregistered = {
            row["agent_name"] for row in rows
            if row.get("roi_status") is None and row["agent_name"] != "unattributed"
        }
        if unregistered:
            _sa = __import__("sqlalchemy")
            for row in rows:
                if row["agent_name"] not in unregistered:
                    continue
                await session.execute(_sa.text("""
                    INSERT INTO agents (project_id, key, name)
                    SELECT p.id, :name, :name FROM projects p WHERE p.key = :project
                    ON CONFLICT (project_id, key) DO NOTHING
                """), {"project": row["project_key"], "name": row["agent_name"]})
            await session.commit()
            logger.info(
                "agent-roi: auto-registered %d previously-unseen agent(s) for project=%s: %s",
                len(unregistered), project, sorted(unregistered),
            )
    # The agents table can contain historical/re-registered rows with the same
    # display name. The LEFT JOIN then repeats an otherwise identical fact
    # rollup row. Keep one deterministic row per project/feature/agent for the
    # dashboard response; the query already contains the aggregated task/spend.
    deduped_rows: dict[tuple[str, str, str], object] = {}
    for row in rows:
        deduped_rows.setdefault((row["project_key"], row["feature"], row["agent_name"]), row)
    rows = list(deduped_rows.values())
    days = max((to_dt - from_dt).total_seconds() / 86400, 1)
    now = datetime.now(timezone.utc).isoformat()
    total_spend = sum(float(row["spend"] or 0) for row in rows)
    agents = []
    for row in rows:
        tasks, spend = int(row["tasks"] or 0), float(row["spend"] or 0)
        baseline_ready = row.get("roi_status") == "ready"
        evidence = row.get("roi_evidence") if isinstance(row.get("roi_evidence"), dict) else {}
        successful_tasks = tasks if baseline_ready else 0
        calc = calculate_roi(ROIInputs(
            tasks, successful_tasks, tasks if baseline_ready else 0, spend,
            float(row["roi_human_minutes_per_task"]) if row.get("roi_human_minutes_per_task") is not None else None,
            float(row["roi_market_hourly_rate"]) if row.get("roi_market_hourly_rate") is not None else None,
        ), days)
        agents.append(AgentROIItem(
            agent_name=row["agent_name"], feature=row["feature"], project=row["project_key"], window_from=from_ts, window_to=to_ts,
            window_days=days, monthly_run_rate_spend_usd=calc["monthly_run_rate_spend"],
            total_tasks=tasks, successful_tasks=successful_tasks, judged_tasks=tasks if baseline_ready else 0, unjudged_tasks=0 if baseline_ready else tasks,
            observed_llm_spend_usd=round(spend, 2),
            pct_of_total_spend=round((spend / total_spend * 100) if total_spend > 0 else 0, 2),
            cost_per_task_usd=round(spend / tasks, 2) if tasks > 0 else None,
            cost_per_outcome_usd=round(spend / successful_tasks, 2) if successful_tasks > 0 else None,
            outcome_unit=evidence.get("outcome_unit") or None,
            outcome_count_label=evidence.get("outcome_count_label") or None,
            human_minutes_per_task=row.get("roi_human_minutes_per_task"),
            human_hours_saved=calc["human_hours_saved"],
            market_hourly_rate=row.get("roi_market_hourly_rate"), market_currency=row.get("roi_market_currency"),
            human_role=row.get("roi_human_role"), geography=row.get("roi_geography"),
            human_value_avoided_usd=calc["human_value_avoided"], net_value_usd=calc["net_value"], roi_pct=calc["roi_pct"],
            confidence=row.get("roi_confidence"),
            status="ready" if baseline_ready else (row.get("roi_status") or "pending"),
            evidence_summary="LLM-estimated human baseline stored at agent registration." if baseline_ready else "ROI estimate is pending registration-time LLM evaluation.", calculation_timestamp=now,
        ))
    return AgentROIResponse(project=project, window_from=from_ts, window_to=to_ts, calculated_at=now, agents=agents)

async def _run_roi_refresh_batch() -> None:
    global _roi_refresh_task_running  # noqa: PLW0603
    _roi_refresh_task_running = True
    _roi_refresh_status.update(status="running", error=None)
    try:
        from roi_worker import run_roi_batch
        processed = await run_roi_batch(batch_size=_roi_refresh_status.get("batch_size"))
        _roi_refresh_status.update(status="completed", processed=processed, completed_at=datetime.now(timezone.utc).isoformat())
        logger.info("manual ROI refresh completed: processed=%s", processed)
    except Exception as exc:  # noqa: BLE001
        _roi_refresh_status.update(status="failed", processed=0, error=f"{type(exc).__name__}: {exc}", completed_at=datetime.now(timezone.utc).isoformat())
        logger.exception("manual ROI refresh failed")
    finally:
        _roi_refresh_task_running = False

@router.post("/agent-roi/refresh", status_code=202)
async def refresh_agent_roi(
    background_tasks: BackgroundTasks,
    force: bool = Query(default=False),
    batch_size: int | None = Query(default=None, ge=1, le=100),
) -> dict:
    if _roi_refresh_task_running:
        return {"status": "running", **_roi_refresh_status}
    _roi_refresh_status.update(status="started", last_started_at=datetime.now(timezone.utc).isoformat(), processed=0, error=None, batch_size=batch_size)
    if force:
        maker = database.get_bg_session_maker() or database.get_session_maker()
        if maker is None:
            raise HTTPException(status_code=503, detail="Postgres unavailable")
        async with maker() as session:
            await session.execute(__import__("sqlalchemy").text("""
                UPDATE agents
                SET roi_status = 'pending',
                    roi_error = NULL,
                    roi_evaluated_at = NULL
                WHERE roi_status IS NULL
                   OR roi_status IN ('pending', 'failed', 'insufficient_evidence')
                   OR (roi_status = 'running' AND roi_evaluated_at < NOW() - INTERVAL '10 minutes')
            """))
            await session.commit()
    background_tasks.add_task(_run_roi_refresh_batch)
    return {"status": "started", "force": force, **_roi_refresh_status}

@router.get("/agent-roi/refresh-status")
async def get_agent_roi_refresh_status() -> dict:
    return {**_roi_refresh_status, "is_running": _roi_refresh_task_running}

@router.get("/agent-roi/{agent_name}", response_model=AgentROIResponse)
async def get_agent_roi_detail(agent_name: str, project: str, from_ts: Annotated[str, Query(alias="from")], to_ts: Annotated[str, Query(alias="to")]):
    result = await get_agent_roi(project, from_ts, to_ts)
    result.agents = [a for a in result.agents if a.agent_name == agent_name]
    return result
