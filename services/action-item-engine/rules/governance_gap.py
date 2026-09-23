"""Rule: governance_gap — detect agents operating without full FinOps tag set.

Trigger: calls in the window have missing required AEP attribution dimensions
         (feature / team / agent_name / environment / usecase).
Data source: Postgres ``llm_call_facts`` via the asyncpg pool (NOT Langfuse).
quality_risk: none (governance enforcement, not quality change)
payload: {"block_at_gateway": true, "agent": <name>, "missing_tags": [...]}

Why Postgres, not Langfuse (workstream 3): the previous implementation paginated
``trace.list`` up to 2000 traces per project and routinely exceeded the 60s
per-rule timeout, so it was disabled in the scheduler. ``llm_call_facts`` already
mirrors every call's attribution columns (migration 0007 + usecase in 0010), so a
single aggregate query computes the same signal well within the timeout.

Missing-tag definition mirrors ``untagged_spend``: a dimension is "missing" when
its column is NULL or ''. ``project_key`` is NOT NULL by schema, so ``ae.project``
is never reported missing here.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from models.domain import ActionItemCandidate, compute_scope_hash

logger = logging.getLogger(__name__)

# Column → required-tag name. project_key (ae.project) is NOT NULL so it is
# never a gap and is intentionally omitted.
_DIMENSION_TAGS: list[tuple[str, str]] = [
    ("feature", "ae.feature"),
    ("team", "ae.team"),
    ("agent_name", "ae.agent_name"),
    ("environment", "ae.environment"),
    ("usecase", "ae.usecase"),
]

# Single aggregate: one row per agent bucket, each column True when ANY call for
# that agent is missing that dimension (mirrors the old union-across-traces).
# ``{cutoff_clause}`` is filled with an extra ``AND start_time >= $3`` floor when a
# durable ingestion checkpoint exists (see evaluate_governance_gap), so a manual DB
# clear is not silently undone by aggregating pre-cutoff facts.
_GOVERNANCE_QUERY = """
SELECT
    COALESCE(NULLIF(agent_name, ''), 'unknown') AS agent,
    bool_or(feature      IS NULL OR feature      = '') AS missing_feature,
    bool_or(team         IS NULL OR team         = '') AS missing_team,
    bool_or(agent_name   IS NULL OR agent_name   = '') AS missing_agent_name,
    bool_or(environment  IS NULL OR environment  = '') AS missing_environment,
    bool_or(usecase      IS NULL OR usecase      = '') AS missing_usecase,
    count(*)                                            AS n
FROM llm_call_facts
WHERE project_key = $1 AND start_time >= $2{cutoff_clause}
GROUP BY COALESCE(NULLIF(agent_name, ''), 'unknown')
HAVING bool_or(feature     IS NULL OR feature     = '')
    OR bool_or(team        IS NULL OR team        = '')
    OR bool_or(agent_name  IS NULL OR agent_name  = '')
    OR bool_or(environment IS NULL OR environment = '')
    OR bool_or(usecase     IS NULL OR usecase     = '')
"""


async def evaluate_governance_gap(
    project_id: uuid.UUID,
    window_hours: int,
    langfuse: Optional[Any] = None,  # accepted for signature parity; unused
    pool: Optional[Any] = None,
    cutoff: Optional[datetime] = None,
) -> list[ActionItemCandidate]:
    """Evaluate governance_gap for all agents under ``project_id``.

    ``project_id`` is the project KEY string during rule eval (scheduler passes
    the Langfuse/project tag), matching ``llm_call_facts.project_key``.

    ``cutoff`` is the durable ingestion checkpoint (shared with the economics
    service, threaded in by the scheduler). When present it floors the aggregate
    window via an extra ``AND start_time >= $3`` predicate so pre-cutoff facts —
    e.g. traffic that a manual DB clear was meant to forget — are never analyzed.

    Returns [] on any error or when the pool is unavailable — best-effort.
    """
    if pool is None:
        logger.debug("governance_gap: no pool — skipping (Postgres-backed rule)")
        return []

    project_key = str(project_id)
    from_ts = datetime.now(timezone.utc) - timedelta(hours=window_hours)

    params: list[Any] = [project_key, from_ts]
    cutoff_clause = ""
    if cutoff is not None:
        params.append(cutoff)
        cutoff_clause = f" AND start_time >= ${len(params)}"
    query = _GOVERNANCE_QUERY.format(cutoff_clause=cutoff_clause)

    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
    except Exception as exc:
        logger.warning("governance_gap: llm_call_facts query failed for project=%s: %s", project_key, exc)
        return []

    candidates: list[ActionItemCandidate] = []
    for row in rows:
        agent_name = row["agent"]
        missing_tags = [
            tag for col, tag in _DIMENSION_TAGS
            if row[f"missing_{col}"]
        ]
        if not missing_tags:
            continue
        scope = {"agent": agent_name}
        candidates.append(ActionItemCandidate(
            id=uuid.uuid4(),
            project_id=project_id,
            kind="governance_gap",
            scope=scope,
            scope_hash=compute_scope_hash(scope),
            # Intentionally 0: governance_gap is an attribution/enforcement signal,
            # not a cost lever — it does not save money. (Do NOT copy a
            # savings_band here; see the 5 savings-emitting rules.)
            est_savings_usd_yr=0.0,
            quality_risk="none",
            payload={
                "block_at_gateway": True,
                "agent": agent_name,
                "missing_tags": sorted(missing_tags),
                "sample_size": int(row["n"]),
            },
        ))
        logger.info(
            "governance_gap triggered for project=%s agent=%s missing=%s",
            project_key, agent_name, sorted(missing_tags),
        )

    return candidates
