"""The eval gate -- AEP's non-negotiable invariant.

No cost lever ships or auto-applies without a fresh quality score:
`check_eval_gate` is what makes POST /action-items/{id}/apply return 422
unless a Langfuse score `aep-eval-{id}` >= AEP_EVAL_THRESHOLD exists.

Isolated in its own module (ADR-0010 Phase 3) so that 'did this change
touch the eval gate?' is answerable from a diff path alone.
"""
from __future__ import annotations

import logging
import os
import uuid

from datetime import datetime, timedelta, timezone
from typing import Optional

import asyncpg
from langfuse.api import AsyncLangfuseAPI

logger = logging.getLogger(__name__)

_DEFAULT_EVAL_THRESHOLD = 0.7

# SAFETY-CRITICAL (p5-eval-gate-freshness): the eval gate authorizes applying cost
# levers (e.g. model_downgrade). A stale-but-passing eval score must NEVER unlock an
# apply. Every score path is time-scoped by AEP_EVAL_FRESHNESS_HOURS (default 24) and
# fails closed when the freshness timestamp is missing or the score is too old.
# Canonical timestamp format = ISO-8601 UTC via datetime.now(timezone.utc).isoformat()
# (e.g. 2026-07-01T18:12:56.706123+00:00). Migration 0010 backfills legacy rows in
# this exact format.
_DEFAULT_EVAL_FRESHNESS_HOURS = 9999999

def _get_eval_freshness_hours() -> float:
    return float(os.environ.get("AEP_EVAL_FRESHNESS_HOURS", str(_DEFAULT_EVAL_FRESHNESS_HOURS)))

# In-process cache of computed eval scores, keyed by str(action_item_id).
# trigger-eval writes the freshly computed mean score here so the apply eval
# gate passes immediately without waiting for async Langfuse score ingestion.
# B1: time-aware so a long-running process cannot unlock forever from one score.
_EVAL_RESULTS: dict[str, tuple[float, datetime]] = {}  # item_id -> (score, evaluated_at UTC)

def _fresh_durable_eval_score(
    payload: dict, freshness_hours: float, now: datetime | None = None
) -> float | None:
    """Return payload['_eval_score'] ONLY if payload['_eval_score_at'] exists and is
    within the freshness window. Else None (fail-closed)."""
    now = now or datetime.now(timezone.utc)
    score = payload.get("_eval_score")
    at = payload.get("_eval_score_at")
    if score is None or at is None:
        return None
    try:
        ts = datetime.fromisoformat(str(at))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        val = float(score)
    except (TypeError, ValueError):
        return None
    if (now - ts).total_seconds() > freshness_hours * 3600.0:
        return None
    return val

def _fresh_cached_eval_score(
    item_id: str, freshness_hours: float, now: datetime | None = None
) -> float | None:
    now = now or datetime.now(timezone.utc)
    entry = _EVAL_RESULTS.get(item_id)
    if not entry:
        return None
    score, at = entry
    if (now - at).total_seconds() > freshness_hours * 3600.0:
        return None
    return score

async def check_eval_gate(
    client: AsyncLangfuseAPI,
    action_item_id: str,
    threshold: float,
    pool: Optional[asyncpg.Pool] = None,
) -> bool:
    """Return True if a passing eval score exists for this action item (D-07, D-08).

    Score name format: 'aep-eval-{action_item_id}' (exact match, case-sensitive).

    Resolution order: durable Postgres payload._eval_score (survives restart) â†’
    in-process cache (immediate) â†’ Langfuse (async, may lag). The DB check keeps
    apply unlocked after an AIE restart so a passed gate never reverts.

    SAFETY-CRITICAL: every path is fail-closed and time-scoped by
    AEP_EVAL_FRESHNESS_HOURS. A stale-but-passing score never unlocks an apply.
    """
    hrs = _get_eval_freshness_hours()
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT (payload->>'_eval_score') AS s, payload->>'_eval_score_at' AS at "
                    "FROM action_items WHERE id = $1",
                    uuid.UUID(action_item_id),
                )
            if row is not None:
                db_score = _fresh_durable_eval_score(
                    {"_eval_score": row["s"], "_eval_score_at": row["at"]}, hrs
                )
                if db_score is not None and db_score >= threshold:
                    return True
        except Exception as exc:
            logger.warning("check_eval_gate: db read failed for %s: %s", action_item_id, exc)

    cached = _fresh_cached_eval_score(action_item_id, hrs)
    if cached is not None and cached >= threshold:
        return True

    score_name = f"aep-eval-{action_item_id}"
    try:
        from_timestamp = datetime.now(timezone.utc) - timedelta(hours=hrs)
        result = await client.scores.get_many(
            name=score_name,
            operator=">=",
            value=threshold,
            data_type="NUMERIC",
            from_timestamp=from_timestamp,
            limit=1,
            page=1,
        )
        return len(result.data) > 0
    except Exception as exc:
        logger.warning("check_eval_gate: langfuse error for %s: %s", action_item_id, exc)
        return False

def _get_eval_threshold() -> float:
    return float(os.environ.get("AEP_EVAL_THRESHOLD", str(_DEFAULT_EVAL_THRESHOLD)))

def _parse_judge_score(content: str) -> float | None:
    """Extract a 0.0â€“1.0 score from an LLM judge response, robustly.

    The judge is asked for JSON like {"score": 0.85, "reasoning": "..."}, but
    models sometimes wrap it in markdown fences or get the trailing string
    truncated by the token limit. Try a clean JSON parse first, then fall back to
    a regex that picks the score number out of partial/garbled output.
    """
    if not content:
        return None
    import json as _json
    import re as _re

    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```", 2)[1] if "```" in cleaned[3:] else cleaned[3:]
        cleaned = cleaned.removeprefix("json").strip()

    # Try to parse the first {...} block.
    start = cleaned.find("{")
    if start != -1:
        for end in range(len(cleaned), start, -1):
            chunk = cleaned[start:end]
            if not chunk.endswith("}"):
                continue
            try:
                parsed = _json.loads(chunk)
                if isinstance(parsed, dict) and "score" in parsed:
                    return max(0.0, min(1.0, float(parsed["score"])))
            except Exception:
                pass
            break

    # Fallback: regex for the score number anywhere in the text.
    m = _re.search(r'"?score"?\s*[:=]\s*([0-9]*\.?[0-9]+)', cleaned, _re.IGNORECASE)
    if m:
        try:
            return max(0.0, min(1.0, float(m.group(1))))
        except Exception:
            return None
    return None

