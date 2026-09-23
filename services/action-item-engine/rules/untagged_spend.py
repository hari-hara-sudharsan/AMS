"""Rule: untagged_spend — per-project share of cost lacking full AEP attribution.

Trigger: incompletely_tagged_cost / project_total_cost > UNTAGGED_SPEND_THRESHOLD
Data source: LiteLLM /spend/logs API via litellm_client httpx.AsyncClient (D-05)
quality_risk: none (no model/config change; surfaces for investigation)
payload: {"action": "investigate", "untagged_cost_usd": <amount>}

MULTI-TENANCY (CLAUDE.md): the previous version computed an org-wide untagged
share and attributed the SAME number to every project. This is wrong under
row-scoped multi-tenancy. We now:
  1. window-filter records to the evaluation window (Pitfall 6: /spend/logs date
     params return aggregates not records, so we drop the date params and filter
     by record timestamp in Python), and
  2. scope to records carrying THIS project's tag (ae.project:<key>), then measure
     the cost share that is MISSING the finer required tags (feature/team/etc).
Spend with no ae.project tag at all cannot be attributed to any tenant and is left
to a dedicated org-level report, not charged to an arbitrary project.

NOTE: RESEARCH.md Pitfall 6 — LiteLLM /spend/logs with date params returns
aggregate, not records. Fetch without date params to get full record list.
"""
from __future__ import annotations

import json as _json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash

logger = logging.getLogger(__name__)

_DEFAULT_UNTAGGED_THRESHOLD = 0.10  # 10%
# Finer attribution tags a fully-tagged record must carry (beyond ae.project).
_REQUIRED_ATTR_PREFIXES = ("ae.feature", "ae.team", "ae.usecase", "ae.agent_name")
_TIME_KEYS = ("startTime", "start_time", "timestamp", "request_time", "created_at")


def _parse_tags_value(raw: Any) -> list | None:
    """Return a list from raw tag value, handling both list and JSON-encoded string."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = _json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except (ValueError, TypeError):
            pass
    return None


def _record_tags(record: dict[str, Any]) -> list:
    # LiteLLM stores tags in `request_tags` (primary) or `tags` (fallback).
    # Older proxy versions used `tags` or nested metadata.tags — check all.
    # LiteLLM versions vary: some return `request_tags`/`metadata` as parsed
    # JSON objects, others return them as JSON-encoded strings. Handle both.
    for key in ("request_tags", "tags"):
        raw = record.get(key)
        if raw is None:
            continue
        result = _parse_tags_value(raw)
        if result is not None:
            return result

    metadata = record.get("metadata") or {}
    if isinstance(metadata, str):
        try:
            metadata = _json.loads(metadata)
        except (ValueError, TypeError):
            metadata = {}
    if isinstance(metadata, dict):
        result = _parse_tags_value(metadata.get("tags"))
        if result is not None:
            return result
    return []


def _belongs_to_project(record: dict[str, Any], project_tag: str) -> bool:
    """True if the record carries this project's ae.project tag."""
    return any(
        isinstance(t, str) and t == f"ae.project:{project_tag}"
        for t in _record_tags(record)
    )


def _is_incompletely_tagged(record: dict[str, Any]) -> bool:
    """True if the record is missing one or more finer required AEP tags."""
    present = {
        t.split(":", 1)[0]
        for t in _record_tags(record)
        if isinstance(t, str) and ":" in t
    }
    return any(prefix not in present for prefix in _REQUIRED_ATTR_PREFIXES)


def _parse_record_time(record: dict[str, Any]) -> Optional[datetime]:
    """Best-effort parse of a record timestamp from common LiteLLM keys."""
    for key in _TIME_KEYS:
        raw = record.get(key)
        if not raw:
            continue
        try:
            if isinstance(raw, (int, float)):
                return datetime.fromtimestamp(raw, tz=timezone.utc)
            ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        except (ValueError, OSError):
            continue
    return None


async def evaluate_untagged_spend(
    project_id: uuid.UUID,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    litellm_client: Optional[httpx.AsyncClient],
    untagged_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate untagged_spend rule for project.

    Returns [] if litellm_client is None, on error, or if no untagged spend.
    """
    if litellm_client is None:
        logger.debug("untagged_spend: no litellm_client configured, skipping")
        return []

    threshold = untagged_threshold if untagged_threshold is not None else float(
        os.environ.get("UNTAGGED_SPEND_THRESHOLD", str(_DEFAULT_UNTAGGED_THRESHOLD))
    )

    try:
        resp = await litellm_client.get("/spend/logs")
        resp.raise_for_status()
        raw = resp.json()
    except Exception as exc:
        logger.warning("untagged_spend: litellm_client error: %s", exc)
        return []

    # Handle both list and {"data": [...]} response shapes (RESEARCH.md Pitfall 6)
    if isinstance(raw, dict):
        records = raw.get("data") or []
    elif isinstance(raw, list):
        records = raw
    else:
        logger.warning("untagged_spend: unexpected /spend/logs response shape: %s", type(raw))
        return []

    if not records:
        return []

    # Window filter: /spend/logs returns full history (date params would aggregate),
    # so bound to the evaluation window in Python. Records without a parseable
    # timestamp are kept (best-effort) rather than silently dropped.
    window_from = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    project_tag = str(project_id)

    total_cost = 0.0
    untagged_cost = 0.0
    total_calls = 0
    untagged_calls = 0
    for record in records:
        if not isinstance(record, dict):
            continue
        ts = _parse_record_time(record)
        if ts is not None and ts < window_from:
            continue
        # Scope to THIS project's spend (fixes org-wide-attributed-per-project bug).
        if not _belongs_to_project(record, project_tag):
            continue
        cost = float(record.get("spend") or record.get("total_cost") or 0.0)
        total_cost += cost
        total_calls += 1
        if _is_incompletely_tagged(record):
            untagged_cost += cost
            untagged_calls += 1

    if total_calls == 0:
        sample_tags = [
            _record_tags(r) for r in records[:3] if isinstance(r, dict)
        ]
        logger.info(
            "untagged_spend: 0 project-matching records for project=%s "
            "(window=%dh, total_records=%d). "
            "Check that ae.project:%s appears in request_tags. "
            "Sample request_tags from first 3 records: %s",
            project_tag, window_hours, len(records), project_tag, sample_tags,
        )
        return []

    # Use the higher of cost-share and call-count-share as the untagged signal.
    # Call-count ratio catches attribution gaps even when untagged calls happen to
    # use cheap models (which would produce a misleadingly low cost ratio).
    cost_share = (untagged_cost / total_cost) if total_cost > 0 else 0.0
    count_share = untagged_calls / total_calls
    untagged_share = max(cost_share, count_share)
    logger.info(
        "untagged_spend: project=%s cost_share=%.4f count_share=%.4f "
        "untagged_share=%.4f threshold=%.4f "
        "(untagged_calls=%d/%d untagged_cost=%.6f/%.6f)",
        project_tag, cost_share, count_share, untagged_share, threshold,
        untagged_calls, total_calls, untagged_cost, total_cost,
    )
    if untagged_share <= threshold:
        return []

    scope = {"project": str(project_id)}
    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="untagged_spend",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        # Intentionally 0: untagged_spend is a governance/attribution signal, not
        # a cost lever — it surfaces spend to investigate, it does not save money.
        # (Do NOT copy a savings_band here — see the 5 savings-emitting rules.)
        est_savings_usd_yr=0.0,
        quality_risk="none",
        payload={
            "action": "investigate",
            "untagged_cost_usd": round(untagged_cost, 4),
            "untagged_calls": untagged_calls,
            "total_calls": total_calls,
            "untagged_share": round(untagged_share, 4),
            "cost_tracking_available": total_cost > 0,
        },
    )
    logger.info(
        "untagged_spend triggered for project=%s untagged_share=%.2f untagged_cost=%.4f untagged_calls=%d/%d",
        project_id, untagged_share, untagged_cost, untagged_calls, total_calls,
    )
    return [candidate]
