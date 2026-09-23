"""Shared ingestion-checkpoint access for the Action-Item Engine.

Both the scheduler (rule-window flooring) and the direct ``llm_call_facts``
readers (``rules.governance_gap``, ``verify_runner``) must floor their analysis
windows to the SAME durable cutoff the economics service uses, so a manual DB
clear (which stamps ``ingestion_checkpoint`` to ``now()``) is not silently undone
by regenerating opportunities/verdicts out of pre-cutoff traces.

Lives in its own module (not ``scheduler``) so ``rules.governance_gap`` can import
it without a circular import (``scheduler`` imports the rules). ``scheduler``
re-exports ``get_ingest_cutoff`` as ``_get_ingest_cutoff`` for compatibility.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


async def get_ingest_cutoff(pool: Any) -> "datetime | None":
    """Read the durable ingestion cutoff shared with the economics service.

    The Action-Item Engine reads the SAME ``ingestion_checkpoint`` row that
    ``scripts/clear_db.py`` stamps and the economics syncs floor against. This
    lets a manual DB clear (which advances the cutoff to ``now()``) also stop the
    AIE from regenerating optimization opportunities out of pre-cutoff Langfuse
    traces — the rules read Langfuse directly, so without this floor a clear is
    silently undone on the next evaluation cycle.

    Effective floor = ``max(table cutoff, ECONOMICS_INGEST_CUTOFF env)`` — the
    same precedence the economics ``ingest_checkpoint`` module uses. Fails OPEN
    (returns ``None`` = no floor) if the table is missing (pre-migration) or any
    error occurs, so existing behavior is preserved and this is strictly additive.
    """
    candidates: list[datetime] = []
    raw = os.environ.get("ECONOMICS_INGEST_CUTOFF", "").strip()
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            candidates.append(dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc))
        except ValueError:
            logger.warning("checkpoint: invalid ECONOMICS_INGEST_CUTOFF=%r (ignored)", raw)
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT cutoff_ts FROM ingestion_checkpoint WHERE scope = 'global'"
                )
            if row and row["cutoff_ts"] is not None:
                ts = row["cutoff_ts"]
                candidates.append(ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc))
        except Exception as exc:  # noqa: BLE001 -- fail open (table may not exist yet)
            logger.debug("checkpoint: ingest cutoff read failed (no floor): %s", exc)
    return max(candidates) if candidates else None
