"""Rule: enable_cache — low cache utilization on a feature that would benefit.

Trigger: cache_hit_rate < CACHE_HIT_THRESHOLD AND repeated_intent_rate > CACHE_INTENT_THRESHOLD
Data source: Langfuse traces with cache_hit metadata + (when available) input content (D-05)
quality_risk: none (enabling cache does not change model behavior)
payload: {"enable_semantic_cache": true, "route": feature, "similarity_threshold": 0.92}

repeated_intent_rate is measured TWO ways, picked by data availability:
  1. content_repeat: fraction of traces whose normalized input is a near-duplicate
     of another trace's. This is the real signal — used when input content is present
     (dev/staging).
  2. volume fallback: in prod, prompt/completion content is dropped at the Collector
     (PII tenet, CLAUDE.md), so input is unavailable. We cannot prove intent repeats,
     so we fall back to a VOLUME gate (>= CACHE_MIN_VOLUME traces) plus low hit rate —
     i.e. "enough traffic that caching is worth evaluating", and flag low_confidence.
The old heuristic (repeated_intent_rate = 1 - cache_hit_rate) was removed: it just
restated the hit-rate condition twice and measured no intent at all.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import annualize, fetch_scoped_traces, scaled_band, trace_cost

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100
_MIN_TRACES = 5
_DEFAULT_INTENT_THRESHOLD = 0.3
_DEFAULT_CACHE_HIT_THRESHOLD = 0.1
_DEFAULT_MIN_VOLUME = 50  # prod fallback: traffic floor when content is unavailable


def _normalize_input(value: Any) -> Optional[str]:
    """Normalize a trace input to a string for near-duplicate hashing.

    Returns None when content is absent (e.g. dropped at Collector in prod).
    """
    if value is None:
        return None
    text = value if isinstance(value, str) else str(value)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text or None


def _content_repeat_rate(traces: list) -> Optional[float]:
    """Fraction of traces whose normalized input collides with another trace.

    Returns None when too few traces carry input content to measure (prod).
    """
    hashes: list[str] = []
    for t in traces:
        norm = _normalize_input(getattr(t, "input", None))
        if norm is not None:
            hashes.append(hashlib.md5(norm.encode()).hexdigest())
    if len(hashes) < 2:
        return None
    counts: dict[str, int] = {}
    for h in hashes:
        counts[h] = counts.get(h, 0) + 1
    repeated = sum(c for c in counts.values() if c > 1)
    return repeated / len(hashes)


async def evaluate_enable_cache(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    litellm_client: Any = None,
    intent_threshold: Optional[float] = None,
    cache_hit_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate enable_cache rule for a specific (project, feature)."""
    intent_t = intent_threshold if intent_threshold is not None else float(
        os.environ.get("CACHE_INTENT_THRESHOLD", str(_DEFAULT_INTENT_THRESHOLD))
    )
    hit_t = cache_hit_threshold if cache_hit_threshold is not None else float(
        os.environ.get("CACHE_HIT_THRESHOLD", str(_DEFAULT_CACHE_HIT_THRESHOLD))
    )
    min_volume = int(os.environ.get("CACHE_MIN_VOLUME", str(_DEFAULT_MIN_VOLUME)))

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    # fields="core,io" so input content is included when the Collector hasn't
    # dropped it (dev/staging); in prod io is absent and we fall back to volume.
    try:
        traces = await fetch_scoped_traces(
            langfuse,
            tags=[f"ae.project:{project_id}", f"ae.feature:{feature}"],
            from_ts=from_ts,
            to_ts=now,
            fields="core,io,metrics",
        )
    except Exception as exc:
        logger.warning("enable_cache: langfuse.trace.list error: %s", exc)
        return []

    if len(traces) < _MIN_TRACES:
        return []

    cache_hit_count = 0
    for trace in traces:
        metadata = getattr(trace, "metadata", {}) or {}
        if isinstance(metadata, dict) and metadata.get("cache_hit") is True:
            cache_hit_count += 1

    total = len(traces)
    cache_hit_rate = cache_hit_count / total
    if cache_hit_rate >= hit_t:
        return []

    # Real repeated-intent signal from input content, when available.
    content_repeat = _content_repeat_rate(traces)
    if content_repeat is not None:
        if content_repeat <= intent_t:
            return []
        repeated_intent_rate = content_repeat
        low_confidence = False
    else:
        # Prod fallback: content dropped (PII). Can't prove intent repeats —
        # gate on traffic volume instead and mark the item low-confidence.
        if total < min_volume:
            logger.debug(
                "enable_cache: no input content and volume %d < min %d — skip "
                "project=%s feature=%s",
                total, min_volume, project_id, feature,
            )
            return []
        repeated_intent_rate = None
        low_confidence = True

    scope = {"feature": feature}
    # Savings band: eliminating duplicate calls avoids their spend. Base the
    # estimate on the share of window spend attributable to duplicate calls,
    # annualized; the low/mid/high factors (0.5/0.7/0.9) model the expected
    # cache hit-rate on those duplicates (not every duplicate hits the cache).
    total_cost_window = sum(trace_cost(t) for t in traces)
    fallback_dup_rate = float(os.environ.get("CACHE_FALLBACK_DUP_RATE", "0.2"))
    dup_rate = repeated_intent_rate if repeated_intent_rate is not None else fallback_dup_rate
    duplicate_cost_window = total_cost_window * dup_rate
    base_annual = annualize(duplicate_cost_window, window_hours)
    band = scaled_band(base_annual, 0.5, 0.7, 0.9)
    savings_basis = (
        f"duplicate-call spend (${round(total_cost_window, 4)} × {round(dup_rate, 3)} "
        f"dup-rate) annualized × expected hit-rate 0.5/0.7/0.9"
    )
    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="enable_cache",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],  # point estimate = savings_band mid
        quality_risk="none",
        payload={
            "_litellm_endpoint": "",  # CP handles enable_cache internally via feature_cache_settings
            "cache_params": {
                "enabled": True,
                "similarity_threshold": 0.92,
            },
            "route": feature,
            "cache_hit_rate": round(cache_hit_rate, 3),
            "repeated_intent_rate": (
                round(repeated_intent_rate, 3) if repeated_intent_rate is not None else None
            ),
            "sample_size": total,
            "low_confidence": low_confidence,
            "savings_band": band,
            "savings_basis": savings_basis,
        },
    )
    logger.info(
        "enable_cache triggered for project=%s feature=%s cache_hit_rate=%.2f "
        "content_repeat=%s low_confidence=%s",
        project_id, feature, cache_hit_rate,
        None if content_repeat is None else round(content_repeat, 2), low_confidence,
    )
    return [candidate]
