"""Postgres read-model query paths for the standalone metric endpoints (Phase 2).

These functions answer the per-metric endpoints directly from the AEP-owned
``llm_call_facts`` table (synced from LiteLLM spend logs) instead of paginating raw
traces — and a second pass of raw observations — from the Langfuse REST API. The
gateway writes spend/token accounting authoritatively to the same Postgres, so
facts are the source of truth for everything except eval scores (outcome /
guardrail_breach), which remain Langfuse-only until a scores mirror lands.

Design contract
---------------
* Each function returns the matching Pydantic response model, or ``None`` when the
  read model is unavailable (no engine / no DATABASE_URL). ``None`` signals the
  caller to fall back to the Langfuse path, so unit tests and DB-less environments
  keep their existing behaviour unchanged.
* A zero-row window is a *legitimate* answer and is returned (not ``None``).
* ``truncated`` is always ``False`` — the read model has no 1000-row cap.
* All queries use a half-open ``[from, to)`` range on ``start_time`` so the
  covering indexes (``start_time`` / ``(project_key, start_time)``) do a range scan
  instead of a full table scan.
* Multi-tenancy: every query is scoped by ``project_key`` (and optional ``feature``)
  so a tenant only ever sees its own rows — matching the Langfuse tag filter.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa

import database
import ingest_checkpoint
import mirror_retention
import scores_cache
from models.responses import (
    CostByFeatureResponse,
    CostHistogramResponse,
    CostPerTaskResponse,
    CostTrendSeriesResponse,
    FeatureBreakdownItem,
    HistogramBucket,
    AgentComplianceItem,
    EnvSpendItem,
    ModelDistributionItem,
    ModelDistributionResponse,
    TagComplianceResponse,
    TeamSpendItem,
    TokenSummaryResponse,
    TrendSeriesPoint,
)

logger = logging.getLogger(__name__)


def read_model_enabled() -> bool:
    """Phase 2 master switch. Default ON; ECONOMICS_METRICS_SOURCE=langfuse disables."""
    return os.environ.get("ECONOMICS_METRICS_SOURCE", "read_model").strip().lower() != "langfuse"


def scores_read_model_enabled() -> bool:
    """Phase 6 scores cutover switch. Default ON (serve eval scores from the
    langfuse_scores Postgres mirror); set ECONOMICS_SCORES_SOURCE=langfuse to force
    the legacy live-REST path.

    The mirror is the source of truth: an empty window is authoritative when an
    ingestion checkpoint exists or the sync is fresh (see the callers below), and
    only a never-synced, no-checkpoint mirror falls back to live Langfuse.
    """
    return os.environ.get("ECONOMICS_SCORES_SOURCE", "read_model").strip().lower() in {"read_model", "mirror"}


# The scores mirror is only trustworthy for an *empty* window if its sync has run
# recently. Twice the sync lookback gives a comfortable margin: if the langfuse_scores
# sync has not succeeded within this age, an empty result is treated as "not yet
# populated / stalled" and the caller falls back to live Langfuse REST rather than
# silently serving zero outcomes / zero breaches to the dashboard.
_SCORES_MIRROR_MAX_AGE_SECONDS = 2 * int(os.environ.get("ECONOMICS_SCORES_LOOKBACK_HOURS", "24")) * 3600


def _scores_fresh_cache_ttl() -> float:
    try:
        return float(os.environ.get("ECONOMICS_SCORES_FRESH_CACHE_TTL_SECONDS", "30"))
    except (TypeError, ValueError):
        return 30.0


# In-process TTL cache for the freshness-guard boolean: (expiry_monotonic, value).
# Removes the per-request metrics_sync_state SELECT while the mirror is warm.
_scores_fresh_cache: tuple[float, bool] | None = None


async def _scores_mirror_fresh(session) -> bool:
    """Return True when the langfuse_scores sync has recently succeeded.

    Guards the cutover: a zero-row window from a FRESH mirror is a real empty
    window (serve ``{}``/``set()``), but a zero-row window from a stale or
    never-populated mirror must fall back to live-REST (caller returns ``None``).

    The boolean result is cached in-process for a short TTL
    (``ECONOMICS_SCORES_FRESH_CACHE_TTL_SECONDS``, default 30s) so warm empty-window
    reads don't run the ``metrics_sync_state`` SELECT on every request.
    """
    global _scores_fresh_cache
    now = time.monotonic()
    cached = _scores_fresh_cache
    if cached is not None and now < cached[0]:
        return cached[1]
    row = (await session.execute(sa.text(
        "SELECT last_success_at FROM metrics_sync_state WHERE source = 'langfuse_scores'"
    ))).first()
    if row is None or row[0] is None:
        _scores_fresh_cache = (now + _scores_fresh_cache_ttl(), False)
        return False
    last = row[0]
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    value = (datetime.now(timezone.utc) - last).total_seconds() <= _SCORES_MIRROR_MAX_AGE_SECONDS
    _scores_fresh_cache = (now + _scores_fresh_cache_ttl(), value)
    return value


def _sws_superseded_by_cutoff(cutoff: "datetime | None") -> bool:
    """True when an ingestion cutoff was stamped at/after the in-process scores
    working set was built -- meaning it may still hold pre-cutoff (e.g. pre-clear)
    scores and must not be treated as authoritative. Falls open (False) when there
    is no cutoff or no built working set."""
    if cutoff is None:
        return False
    built = scores_cache.built_at()
    if built is None:
        return False
    return cutoff >= built


async def outcome_scores_from_mirror(
    from_dt: datetime,
    to_dt: datetime,
    outcome_threshold: float = 0.7,
) -> dict[str, float] | None:
    """Mirror-backed equivalent of fetchers.fetch_outcome_scores.

    Returns ``{trace_id: value}`` for passing outcome scores in the half-open
    ``[from_dt, to_dt)`` window. GLOBAL (not project-scoped) to match the live
    fetcher exactly — callers intersect with their own trace ids.

    Returns ``None`` only when the read model is unavailable (so the caller falls
    back to Langfuse). A zero-row window legitimately returns ``{}``.
    """
    window_days = (to_dt - from_dt).total_seconds() / 86400.0
    # L2 (mirror) is a bounded cache when eviction is on; older-than-retention
    # windows can't be answered from PG -> fall back to live Langfuse (return None).
    if mirror_retention.eviction_enabled() and window_days > mirror_retention.retention_days():
        return None
    maker = _session_maker()
    if maker is None:
        # No DB engine: the in-process SWS is the only possible source (and a clear
        # also wipes the DB it was built from), so serve the horizon-bounded SWS.
        if scores_cache.enabled() and window_days <= scores_cache.horizon_days():
            cached = scores_cache.outcome_scores(from_dt, to_dt, threshold=outcome_threshold)
            if cached is not None:
                return cached
        return None
    params = {"thr": outcome_threshold, "from_dt": from_dt, "to_dt": to_dt}
    async with maker() as session:
        cutoff = await ingest_checkpoint.get_ingest_cutoff(session)
        # L1 (SWS): authoritative only within its horizon AND when built AFTER the
        # ingestion cutoff. A working set built before a clear still holds pre-clear
        # scores (it serves by score timestamp), so it must be bypassed post-clear.
        if (scores_cache.enabled() and window_days <= scores_cache.horizon_days()
                and not _sws_superseded_by_cutoff(cutoff)):
            cached = scores_cache.outcome_scores(from_dt, to_dt, threshold=outcome_threshold)
            if cached is not None:
                return cached
        rows = (await session.execute(sa.text(
            """
            SELECT trace_id, value
            FROM langfuse_scores
            WHERE name = 'outcome'
              AND value >= :thr
              AND timestamp >= :from_dt AND timestamp < :to_dt
              AND trace_id IS NOT NULL
            """
        ), params)).mappings().all()
        result = {r["trace_id"]: float(r["value"]) for r in rows}
        if result:
            return result
        # Empty window: authoritative (serve {}) when the mirror is trustworthy --
        # an ingestion checkpoint exists (after a clear, empty IS the answer) OR the
        # scores sync has recently succeeded. Only a never-synced, no-checkpoint
        # mirror returns None so the caller falls back to live Langfuse REST.
        return {} if (cutoff is not None or await _scores_mirror_fresh(session)) else None


async def guardrail_breaches_from_mirror(
    from_dt: datetime,
    to_dt: datetime,
) -> set[str] | None:
    """Mirror-backed equivalent of fetchers.fetch_guardrail_breaches.

    Returns the ``set(trace_id)`` with a guardrail_breach score in the half-open
    ``[from_dt, to_dt)`` window. GLOBAL (not project-scoped) to match the live
    fetcher exactly.

    Returns ``None`` only when the read model is unavailable. An empty window
    legitimately returns ``set()``.
    """
    window_days = (to_dt - from_dt).total_seconds() / 86400.0
    # L2 (mirror) is a bounded cache when eviction is on; older-than-retention
    # windows can't be answered from PG -> fall back to live Langfuse (return None).
    if mirror_retention.eviction_enabled() and window_days > mirror_retention.retention_days():
        return None
    maker = _session_maker()
    if maker is None:
        # No DB engine: the in-process SWS is the only possible source (and a clear
        # also wipes the DB it was built from), so serve the horizon-bounded SWS.
        if scores_cache.enabled() and window_days <= scores_cache.horizon_days():
            cached = scores_cache.guardrail_breaches(from_dt, to_dt)
            if cached is not None:
                return cached
        return None
    params = {"from_dt": from_dt, "to_dt": to_dt}
    async with maker() as session:
        cutoff = await ingest_checkpoint.get_ingest_cutoff(session)
        # L1 (SWS): authoritative only within its horizon AND when built AFTER the
        # ingestion cutoff (see outcome_scores_from_mirror for the rationale).
        if (scores_cache.enabled() and window_days <= scores_cache.horizon_days()
                and not _sws_superseded_by_cutoff(cutoff)):
            cached = scores_cache.guardrail_breaches(from_dt, to_dt)
            if cached is not None:
                return cached
        rows = (await session.execute(sa.text(
            """
            SELECT DISTINCT trace_id
            FROM langfuse_scores
            WHERE name = 'guardrail_breach'
              AND timestamp >= :from_dt AND timestamp < :to_dt
              AND trace_id IS NOT NULL
            """
        ), params)).mappings().all()
        breaches = {r["trace_id"] for r in rows}
        if breaches:
            return breaches
        # Empty window: authoritative (serve set()) when the mirror is trustworthy --
        # an ingestion checkpoint exists OR the scores sync has recently succeeded.
        return set() if (cutoff is not None or await _scores_mirror_fresh(session)) else None


def _money(value: Any) -> float:
    return float(value or 0)


def _pct(part: float, total: float) -> float:
    return round(part / total * 100, 1) if total else 0.0


# Per-call fact rows collapse into Langfuse-trace-equivalent TASKS via this key
# (the SDK sets ae.task_id shared across a task's calls; raw LiteLLM falls back to
# task_id / the individual call id). Task-level metrics (cost-per-task, tag
# coverage, per-day / histogram task counts) MUST group by this so they count
# TASKS — matching the attribution/session endpoints — instead of individual LLM
# calls, which previously made cost-per-task and the attribution page disagree.
_TASK_KEY = (
    "COALESCE(NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)

# LiteLLM writes a spend-log row for rejected/failed requests. They have no
# provider usage or billable spend and are attempts, not completed tasks.
# Keep null/legacy statuses visible, but exclude explicit failures from KPI and
# usage aggregates.
_COMPLETED_CALL_SQL = "COALESCE(status, 'success') <> 'failure'"


def _session_maker():
    maker = database.get_session_maker()
    if maker is None:
        database.create_engine()
        maker = database.get_session_maker()
    return maker


def _scope(project: str, feature: str | None, include_feature: bool = True) -> tuple[str, dict[str, Any]]:
    """Build the WHERE clause tail + params for project/feature scoping."""
    params: dict[str, Any] = {"project": project}
    clause = "TRUE" if project == "all" else "project_key = :project"
    if include_feature and feature:
        clause += " AND feature = :feature"
        params["feature"] = feature
    return clause, params


async def facts_present(
    project: str, feature: str | None, from_dt: datetime, to_dt: datetime,
) -> bool | None:
    """Return whether ANY ``llm_call_facts`` row exists in the (project/feature
    scoped) half-open ``[from_dt, to_dt)`` window, or ``None`` when the read model
    is unavailable (no engine).

    Used as a *presence gate* by endpoints whose detail lives ONLY in Langfuse
    observation output and therefore cannot be served from the bounded facts
    mirror (routing decisions ``ae_routed_model`` / compression ratios
    ``aep_compression_*`` are dropped by the spend-log sanitizer). When the mirror
    shows zero calls for the window (e.g. after a DB clear), the endpoint returns
    an empty response instead of stale Langfuse data; when calls exist, it proceeds
    to the Langfuse detail path. This keeps the mirror a *cache* (it decides IF
    there is data) without replicating every Langfuse observation field.
    """
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        row = (await session.execute(sa.text(
            f"""
            SELECT EXISTS(
                SELECT 1 FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
                  AND {_COMPLETED_CALL_SQL}
            ) AS present
            """
        ), params)).mappings().one()
    return bool(row["present"])


async def cost_per_task(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime,
) -> CostPerTaskResponse | None:
    """AN-01 cost-per-task from facts: total spend / distinct TASK count."""
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        row = (await session.execute(sa.text(
            f"""
            SELECT COUNT(*) AS task_count, COALESCE(SUM(task_cost), 0) AS total_cost
            FROM (
                SELECT {_TASK_KEY} AS task_key, SUM(spend_usd) AS task_cost
                FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            ) t
            """
        ), params)).mappings().one()
    task_count = int(row["task_count"] or 0)
    total_cost = _money(row["total_cost"])
    return CostPerTaskResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        cost_per_task_usd=(total_cost / task_count) if task_count else None,
        # Preserve the same source precision used by overview-v2. Formatting is
        # a dashboard responsibility, not an API aggregation responsibility.
        total_cost_usd=total_cost,
        task_count=task_count,
        truncated=False,
    )


async def token_summary(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime,
) -> TokenSummaryResponse | None:
    """Token totals from facts. LiteLLM usage is authoritative (no observation pull)."""
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        row = (await session.execute(sa.text(
            f"""
            SELECT COUNT(DISTINCT {_TASK_KEY}) AS task_count,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
              AND {_COMPLETED_CALL_SQL}
            """
        ), params)).mappings().one()
    has_data = int(row["task_count"] or 0) > 0
    input_tokens = int(row["input_tokens"] or 0)
    output_tokens = int(row["output_tokens"] or 0)
    total_tokens = int(row["total_tokens"] or 0) or (input_tokens + output_tokens)
    return TokenSummaryResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        total_tokens=total_tokens if has_data else None,
        input_tokens=input_tokens if has_data else None,
        output_tokens=output_tokens if has_data else None,
        in_out_ratio=(output_tokens / input_tokens) if input_tokens > 0 else None,
        truncated=False,
    )


async def cost_by_feature(
    project: str, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime,
) -> CostByFeatureResponse | None:
    """Per-feature cost breakdown: tasks grouped by feature. Untagged -> 'untagged'."""
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, None, include_feature=False)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        rows = (await session.execute(sa.text(
            f"""
            SELECT COALESCE(feature, 'untagged') AS feature,
                   COUNT(*) AS task_count,
                   COALESCE(SUM(task_cost), 0) AS cost_usd
            FROM (
                SELECT {_TASK_KEY} AS task_key,
                       MAX(NULLIF(feature, '')) AS feature,
                       SUM(spend_usd) AS task_cost
                FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            ) t
            GROUP BY 1
            """
        ), params)).mappings().all()
    total_cost = sum(_money(r["cost_usd"]) for r in rows)
    features = [
        FeatureBreakdownItem(
            feature=r["feature"],
            cost_usd=round(_money(r["cost_usd"]), 2),
            task_count=int(r["task_count"] or 0),
            pct_of_total=_pct(_money(r["cost_usd"]), total_cost),
        )
        for r in sorted(rows, key=lambda x: _money(x["cost_usd"]), reverse=True)
    ]
    return CostByFeatureResponse(
        project=project, window_from=from_ts, window_to=to_ts, features=features,
    )


async def model_distribution(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime,
) -> ModelDistributionResponse | None:
    """Per-model call count + cost: GROUP BY model (falls back to provider)."""
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        rows = (await session.execute(sa.text(
            f"""
            SELECT COALESCE(NULLIF(model, ''), NULLIF(model_group, ''), NULLIF(provider, ''), 'unknown') AS model,
                   COUNT(*) AS call_count,
                   COALESCE(SUM(spend_usd), 0) AS cost_usd
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1
            """
        ), params)).mappings().all()
    total_calls = sum(int(r["call_count"] or 0) for r in rows)
    models = [
        ModelDistributionItem(
            model=r["model"],
            call_count=int(r["call_count"] or 0),
            cost_usd=round(_money(r["cost_usd"]), 2),
            pct_calls=_pct(int(r["call_count"] or 0), total_calls),
        )
        for r in sorted(rows, key=lambda x: _money(x["cost_usd"]), reverse=True)
    ]
    return ModelDistributionResponse(
        project=project, window_from=from_ts, window_to=to_ts, models=models,
    )


async def cost_trend_series(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime,
) -> CostTrendSeriesResponse | None:
    """Daily cost + TASK + token buckets: tasks bucketed by their first call's date."""
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        rows = (await session.execute(sa.text(
            f"""
            SELECT ts::date AS bucket,
                   COUNT(*) AS task_count,
                   COALESCE(SUM(task_cost), 0) AS cost_usd,
                   COALESCE(SUM(task_tokens), 0) AS token_count
            FROM (
                SELECT {_TASK_KEY} AS task_key,
                       SUM(spend_usd) AS task_cost,
                       SUM(total_tokens) AS task_tokens,
                       MIN(start_time) AS ts
                FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            ) t
            GROUP BY 1 ORDER BY 1
            """
        ), params)).mappings().all()
    series = [
        TrendSeriesPoint(
            date=r["bucket"].isoformat(),
            cost_usd=round(_money(r["cost_usd"]), 2),
            task_count=int(r["task_count"] or 0),
            token_count=int(r["token_count"] or 0),
        )
        for r in rows
    ]
    return CostTrendSeriesResponse(
        project=project, window_from=from_ts, window_to=to_ts, series=series,
    )


async def tag_compliance(
    project: str, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime,
) -> TagComplianceResponse | None:
    """Tag-compliance audit + dark spend + team/agent/env breakdowns from facts."""
    maker = _session_maker()
    if maker is None:
        return None
    params = {"project": project, "from_dt": from_dt, "to_dt": to_dt}
    # Collapse per-call rows into TASKS first (a task's dimension tags are baggage-
    # consistent, so MAX(NULLIF(...)) picks the tag value and feature presence is
    # per task). Every count below is then a TASK count, matching the attribution
    # /compliance endpoint instead of counting individual LLM calls.
    per_task_cte = f"""
        WITH per_task AS (
            SELECT {_TASK_KEY} AS task_key,
                   SUM(spend_usd) AS task_cost,
                   MAX(NULLIF(feature, '')) AS feature,
                   MAX(NULLIF(team, '')) AS team,
                   MAX(NULLIF(agent_name, '')) AS agent_name,
                   MAX(NULLIF(environment, '')) AS environment
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt AND project_key = :project
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1
        )
    """
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        summary = (await session.execute(sa.text(
            per_task_cte + """
            SELECT COUNT(*) AS total_count,
                   COALESCE(SUM(task_cost), 0) AS total_cost,
                   COUNT(*) FILTER (WHERE feature IS NOT NULL) AS tagged_count,
                   COALESCE(SUM(task_cost) FILTER (WHERE feature IS NOT NULL), 0) AS tagged_cost
            FROM per_task
            """
        ), params)).mappings().one()

        async def _breakdown(dimension: str, default: str) -> list[dict[str, Any]]:
            return [dict(r) for r in (await session.execute(sa.text(
                per_task_cte + f"""
                SELECT COALESCE({dimension}, '{default}') AS value,
                       COUNT(*) AS task_count,
                       COALESCE(SUM(task_cost), 0) AS cost_usd,
                       COUNT(*) FILTER (WHERE feature IS NOT NULL) AS tagged_count
                FROM per_task
                GROUP BY 1 ORDER BY cost_usd DESC
                """
            ), params)).mappings().all()]

        # "untagged", not "default" — "default" reads as a real project/team
        # name, not a missing-tag signal (see fix/remove-unknown-stamping).
        team_rows = await _breakdown("team", "untagged")
        agent_rows = await _breakdown("agent_name", "unknown")
        env_rows = await _breakdown("environment", "unknown")

    total_count = int(summary["total_count"] or 0)
    total_cost = _money(summary["total_cost"])
    tagged_count = int(summary["tagged_count"] or 0)
    tagged_cost = _money(summary["tagged_cost"])
    untagged_count = total_count - tagged_count
    dark_spend = total_cost - tagged_cost
    tagged_pct = _pct(tagged_count, total_count)

    by_team = [
        TeamSpendItem(
            team=r["value"], cost_usd=round(_money(r["cost_usd"]), 2),
            task_count=int(r["task_count"] or 0),
            pct_of_total=_pct(_money(r["cost_usd"]), total_cost),
            tagged_pct=_pct(int(r["tagged_count"] or 0), int(r["task_count"] or 0)),
        ) for r in team_rows
    ]
    by_agent = [
        AgentComplianceItem(
            agent_name=r["value"], task_count=int(r["task_count"] or 0),
            cost_usd=round(_money(r["cost_usd"]), 2),
            tagged_pct=_pct(int(r["tagged_count"] or 0), int(r["task_count"] or 0)),
        ) for r in agent_rows
    ]
    by_environment = [
        EnvSpendItem(
            environment=r["value"], cost_usd=round(_money(r["cost_usd"]), 2),
            task_count=int(r["task_count"] or 0),
            pct_of_total=_pct(_money(r["cost_usd"]), total_cost),
        ) for r in env_rows
    ]
    return TagComplianceResponse(
        project=project, window_from=from_ts, window_to=to_ts,
        total_task_count=total_count, tagged_task_count=tagged_count,
        untagged_task_count=untagged_count, tagged_pct=tagged_pct,
        untagged_pct=round(100.0 - tagged_pct, 1),
        total_cost_usd=round(total_cost, 2), tagged_cost_usd=round(tagged_cost, 2),
        dark_spend_usd=round(dark_spend, 2),
        dark_spend_pct=_pct(dark_spend, total_cost),
        by_team=by_team, by_agent=by_agent, by_environment=by_environment,
        truncated=False,
    )


async def cost_histogram(
    project: str, feature: str | None, from_ts: str, to_ts: str,
    from_dt: datetime, to_dt: datetime, num_buckets: int,
) -> CostHistogramResponse | None:
    """Equal-width per-TASK cost histogram (session cost distribution) via
    Postgres width_bucket over each task's summed spend."""
    maker = _session_maker()
    if maker is None:
        return None
    scope, params = _scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)
    per_task = f"""
            SELECT {_TASK_KEY} AS task_key, SUM(spend_usd) AS task_cost
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1
    """
    async with maker() as session:
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        stats = (await session.execute(sa.text(
            f"""
            SELECT COUNT(*) AS n, MIN(task_cost) AS lo, MAX(task_cost) AS hi, AVG(task_cost) AS mean
            FROM ({per_task}) t
            """
        ), params)).mappings().one()
        n = int(stats["n"] or 0)
        if n == 0:
            return CostHistogramResponse(
                project=project, window_from=from_ts, window_to=to_ts,
                buckets=[], task_count=0, min_cost_usd=None, max_cost_usd=None, mean_cost_usd=None,
            )
        lo = _money(stats["lo"])
        hi = _money(stats["hi"])
        mean = _money(stats["mean"])
        if hi == lo:
            buckets = [HistogramBucket(
                bucket_min_usd=round(lo, 6), bucket_max_usd=round(hi, 6),
                count=n, pct_of_total=100.0,
            )]
            return CostHistogramResponse(
                project=project, window_from=from_ts, window_to=to_ts, buckets=buckets,
                task_count=n, min_cost_usd=round(lo, 6), max_cost_usd=round(hi, 6),
                mean_cost_usd=round(mean, 6),
            )
        bucket_params = dict(params, lo=lo, hi=hi, n=num_buckets)
        # LEAST(..., :n) folds the width_bucket overflow bucket (n+1, only the row
        # equal to MAX) back into the last bucket, matching the Python clamp.
        rows = (await session.execute(sa.text(
            f"""
            WITH b AS (
                SELECT LEAST(width_bucket(task_cost, :lo, :hi, :n), :n) AS bkt, COUNT(*) AS c
                FROM ({per_task}) t
                GROUP BY 1
            )
            SELECT g.i AS bkt, COALESCE(b.c, 0) AS c
            FROM generate_series(1, :n) AS g(i)
            LEFT JOIN b ON b.bkt = g.i
            ORDER BY g.i
            """
        ), bucket_params)).mappings().all()
    width = (hi - lo) / num_buckets
    buckets = [
        HistogramBucket(
            bucket_min_usd=round(lo + (int(r["bkt"]) - 1) * width, 6),
            bucket_max_usd=round(lo + int(r["bkt"]) * width, 6),
            count=int(r["c"] or 0),
            pct_of_total=round(100.0 * int(r["c"] or 0) / n, 1),
        )
        for r in rows
    ]
    return CostHistogramResponse(
        project=project, window_from=from_ts, window_to=to_ts, buckets=buckets,
        task_count=n, min_cost_usd=round(lo, 6), max_cost_usd=round(hi, 6),
        mean_cost_usd=round(mean, 6),
    )
