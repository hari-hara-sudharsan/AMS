"""Post-apply verification for the Action-Item Engine (closes the re-measure leg).

``verify_applied_items`` finds action items that were APPLIED long enough ago to
have accumulated post-apply traffic, then compares average cost-per-call for the
item's (project, feature) scope BEFORE vs AFTER the apply. It records a
history-only outcome event — ``verified`` (cost held or improved) or
``verification_regressed`` (cost grew beyond tolerance). It never reverts and
never changes an item's status; the signal is visible via the item's history
endpoint.

Data source: Postgres ``llm_call_facts`` + ``action_item_history`` via the
asyncpg pool. No Langfuse calls. Best-effort: any error is logged and swallowed.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from db import record_action_item_history
from _checkpoint import get_ingest_cutoff

logger = logging.getLogger(__name__)

_DEFAULT_MIN_AGE_HOURS = 24.0
_DEFAULT_MAX_AGE_HOURS = 720.0  # 30d — beyond this, before/after windows measure different regimes
_DEFAULT_TOLERANCE = 0.1
_DEFAULT_INTERVAL_SECONDS = 21600  # 6h
_DEFAULT_BATCH = 20

# Applied items with an applied-history event older than min-age and no
# verified/verification_regressed event yet. Bounded by max-age: for very old
# items the "after" window (now - delta) no longer relates to the pre-apply
# baseline, so verification would attribute unrelated demand shifts to the item.
_PENDING_VERIFY_QUERY = """
SELECT ai.id            AS id,
       ai.project_id    AS project_id,
       ai.kind          AS kind,
       ai.scope->>'feature' AS feature,
       h.applied_at     AS applied_at
FROM action_items ai
JOIN LATERAL (
    SELECT max(changed_at) AS applied_at
    FROM action_item_history
    WHERE action_item_id = ai.id AND to_status = 'applied'
) h ON TRUE
WHERE ai.status = 'applied'
  AND h.applied_at IS NOT NULL
  AND h.applied_at <= now() - make_interval(hours => $1)
  AND h.applied_at >= now() - make_interval(hours => $2)
  AND NOT EXISTS (
      SELECT 1 FROM action_item_history v
      WHERE v.action_item_id = ai.id
        AND v.to_status IN ('verified', 'verification_regressed')
  )
ORDER BY h.applied_at
LIMIT $3
"""

_AVG_COST_QUERY = """
SELECT count(*) AS n, COALESCE(avg(spend_usd), 0)::float8 AS avg_cost
FROM llm_call_facts
WHERE project_key = $1 AND feature = $2
  AND start_time >= $3 AND start_time < $4
"""


async def _resolve_project_key(conn: Any, project_id: Any) -> Optional[str]:
    """Resolve a projects.id UUID to its projects.key slug."""
    if project_id is None:
        return None
    try:
        return await conn.fetchval("SELECT key FROM projects WHERE id = $1", project_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("verify: could not resolve project key for %s: %s", project_id, exc)
        return None


async def _avg_cost_per_call(
    conn: Any, project_key: str, feature: str, start: datetime, end: datetime
) -> tuple[int, float]:
    """Return (call_count, avg_cost_per_call) for a scope over [start, end)."""
    row = await conn.fetchrow(_AVG_COST_QUERY, project_key, feature, start, end)
    if row is None:
        return 0, 0.0
    return int(row["n"]), float(row["avg_cost"])


async def verify_applied_items(app_state: Any) -> None:
    """Verify applied items by re-measuring cost-per-call before vs after apply.

    Records ``verified`` or ``verification_regressed`` history events. History
    only — no status change, no revert.
    """
    pool = getattr(app_state, "pool", None)
    if pool is None:
        logger.debug("verify: no pool — skipping post-apply verification")
        return

    min_age_hours = float(os.environ.get("AEP_VERIFY_MIN_AGE_HOURS", str(_DEFAULT_MIN_AGE_HOURS)))
    max_age_hours = float(os.environ.get("AEP_VERIFY_MAX_AGE_HOURS", str(_DEFAULT_MAX_AGE_HOURS)))
    # Keep the eligibility band sane if misconfigured (max must exceed min).
    max_age_hours = max(max_age_hours, min_age_hours * 2)
    tolerance = float(os.environ.get("AEP_VERIFY_TOLERANCE", str(_DEFAULT_TOLERANCE)))
    batch = int(os.environ.get("AEP_VERIFY_BATCH", str(_DEFAULT_BATCH)))
    delta = timedelta(hours=min_age_hours)

    try:
        async with pool.acquire() as conn:
            rows = await conn.fetch(_PENDING_VERIFY_QUERY, min_age_hours, max_age_hours, batch)
    except Exception as exc:  # noqa: BLE001
        logger.warning("verify: pending-verification query failed: %s", exc)
        return

    if not rows:
        return

    # Durable ingestion cutoff (shared with economics). Both the before- and
    # after-apply windows clamp their start to it so a manual DB clear can't be
    # undone by re-measuring against pre-cutoff facts. Fails open to None (no floor).
    cutoff = await get_ingest_cutoff(pool)

    logger.info("verify: evaluating %d applied item(s) for post-apply verification", len(rows))
    now = datetime.now(timezone.utc)

    for row in rows:
        item_id = row["id"]
        project_id = row["project_id"]
        kind = row["kind"]
        feature = row["feature"]
        applied_at = row["applied_at"]
        if applied_at is not None and applied_at.tzinfo is None:
            applied_at = applied_at.replace(tzinfo=timezone.utc)

        if not feature:
            logger.debug("verify: item %s has no feature scope — skipping", item_id)
            continue

        before_start = applied_at - delta
        after_start = now - delta
        if cutoff is not None:
            before_start = max(before_start, cutoff)
            after_start = max(after_start, cutoff)
        # If the cutoff swallows the whole BEFORE window there is no valid pre-apply
        # baseline — recording a verdict here would compare post-cutoff traffic
        # against nothing. Skip rather than emit a bogus verified/regressed event.
        if before_start >= applied_at:
            logger.info(
                "verify: before-window predates ingestion checkpoint — skipping item %s "
                "(project=%s feature=%s)",
                item_id, project_id, feature,
            )
            continue

        try:
            async with pool.acquire() as conn:
                project_key = await _resolve_project_key(conn, project_id)
                if not project_key:
                    logger.debug("verify: item %s has no resolvable project — skipping", item_id)
                    continue

                before_n, before_avg = await _avg_cost_per_call(
                    conn, project_key, feature, before_start, applied_at
                )
                after_n, after_avg = await _avg_cost_per_call(
                    conn, project_key, feature, after_start, now
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("verify: cost query failed for item %s: %s", item_id, exc)
            continue

        if before_n == 0 or after_n == 0:
            logger.info(
                "verify: item %s skipped — insufficient facts (before_n=%d after_n=%d) "
                "project=%s feature=%s",
                item_id, before_n, after_n, project_key, feature,
            )
            continue

        regressed = after_avg > before_avg * (1.0 + tolerance)
        to_status = "verification_regressed" if regressed else "verified"
        numbers = {
            "before_avg_cost_per_call": round(before_avg, 8),
            "after_avg_cost_per_call": round(after_avg, 8),
            "before_calls": before_n,
            "after_calls": after_n,
            "tolerance": tolerance,
            "window_hours": min_age_hours,
        }
        await record_action_item_history(
            pool, item_id, project_id, kind, feature,
            from_status="applied", to_status=to_status,
            payload=numbers, scope={"feature": feature},
        )
        logger.info(
            "verify: item %s -> %s (before=%.8f after=%.8f project=%s feature=%s)",
            item_id, to_status, before_avg, after_avg, project_key, feature,
        )
