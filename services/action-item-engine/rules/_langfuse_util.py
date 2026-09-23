"""Shared Langfuse helpers for rules.

fetch_scoped_traces: paginate trace.list across pages (fixes the silent
    single-page 100-trace cap that biased every Langfuse-based rule toward the
    most recent 100 traces).
fetch_numeric_scores_by_trace: bulk-fetch numeric scores and group by trace_id
    in one paginated pass (kills the per-trace N+1 in cache_drift).
welch_t: Welch's t-statistic for two unequal-variance samples (no scipy dep).
"""
from __future__ import annotations

import logging
import math
from datetime import datetime
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100
_MAX_TRACE_PAGES = 20  # cap 2000 traces per (project, feature) window
_MAX_SCORE_PAGES = 50  # cap 5000 scores per window


async def fetch_scoped_traces(
    langfuse: AsyncLangfuseAPI,
    tags: list[str],
    from_ts: datetime,
    to_ts: datetime,
    fields: str = "core",
    max_pages: int = _MAX_TRACE_PAGES,
    page_size: int = _PAGE_SIZE,
) -> list:
    """Paginate trace.list across pages and return all traces in the window.

    Callers should keep their own try/except — this raises on transport error
    so the rule can log and return [] (rules are best-effort).
    """
    traces: list = []
    hit_cap = True
    for page in range(1, max_pages + 1):
        result = await langfuse.trace.list(
            tags=tags,
            from_timestamp=from_ts,
            to_timestamp=to_ts,
            limit=page_size,
            page=page,
            fields=fields,
        )
        batch = getattr(result, "data", None) or []
        traces.extend(batch)
        if len(batch) < page_size:
            hit_cap = False
            break
    if hit_cap:
        logger.warning(
            "fetch_scoped_traces: hit max_pages=%d cap (%d traces) for tags=%s — "
            "results truncated; raise _MAX_TRACE_PAGES or narrow the window",
            max_pages, len(traces), tags,
        )
    return traces


async def fetch_numeric_scores_by_trace(
    langfuse: AsyncLangfuseAPI,
    trace_ids: set[str],
    name: Optional[str] = None,
    max_pages: int = _MAX_SCORE_PAGES,
    page_size: int = _PAGE_SIZE,
) -> dict[str, list[float]]:
    """Bulk-fetch numeric scores grouped by trace_id (replaces per-trace N+1).

    Paginates scores.get_many() once and partitions in Python, keeping only
    scores whose trace_id is in `trace_ids`. Returns {trace_id: [values]}.
    """
    grouped: dict[str, list[float]] = {}
    for page in range(1, max_pages + 1):
        kwargs: dict = {"data_type": "NUMERIC", "limit": page_size, "page": page}
        if name is not None:
            kwargs["name"] = name
        result = await langfuse.scores.get_many(**kwargs)
        batch = getattr(result, "data", None) or []
        for s in batch:
            tid = getattr(s, "trace_id", None)
            val = getattr(s, "value", None)
            if tid in trace_ids and val is not None:
                grouped.setdefault(tid, []).append(float(val))
        if len(batch) < page_size:
            break
    return grouped


def welch_t(sample_a: list[float], sample_b: list[float]) -> Optional[float]:
    """Welch's t-statistic for mean(a) - mean(b). None if undefined.

    Positive t means mean(a) > mean(b). Use |t| against a critical value
    (~2.0 ≈ p<0.05 for moderate df) to gate on significance, not raw mean gap.
    """
    n_a, n_b = len(sample_a), len(sample_b)
    if n_a < 2 or n_b < 2:
        return None
    mean_a = sum(sample_a) / n_a
    mean_b = sum(sample_b) / n_b
    var_a = sum((x - mean_a) ** 2 for x in sample_a) / (n_a - 1)
    var_b = sum((x - mean_b) ** 2 for x in sample_b) / (n_b - 1)
    se = math.sqrt(var_a / n_a + var_b / n_b)
    if se == 0:
        # Both samples have zero variance: if their means differ the separation
        # is unbounded (infinitely significant); if equal, no signal.
        if mean_a == mean_b:
            return None
        return math.inf if mean_a > mean_b else -math.inf
    return (mean_a - mean_b) / se


_RECENT_MODEL_SAMPLE = 20


def recent_majority_model(observations: list, recent_n: int = _RECENT_MODEL_SAMPLE) -> Optional[str]:
    """Detect the "current" model via majority vote over the most recent
    ``recent_n`` observations (by ``start_time``), not the full lookback window.

    Rule windows default to 90 days (``RULE_EVAL_WINDOW_HOURS``). A plain
    majority vote across the whole window means that after a model swap, months
    of pre-swap historical volume keep outvoting the new model until the old
    observations finally age out — so model_downgrade/prompt_compress payloads
    (and their re-trigger hash) silently keep reporting the retired model name
    long after traffic has actually moved. Biasing toward the most recent
    observations makes rules reflect what's actually deployed right now.
    """
    named = [
        o for o in observations
        if (getattr(o, "provided_model_name", None) or getattr(o, "model", None))
    ]
    if not named:
        return None
    try:
        named_sorted = sorted(
            named,
            key=lambda o: getattr(o, "start_time", None) or datetime.min,
            reverse=True,
        )
    except TypeError:
        # Mixed naive/aware datetimes (or mocks without a real start_time) —
        # fall back to fetch order rather than crashing the rule.
        named_sorted = named
    recent = named_sorted[:recent_n]
    names = [getattr(o, "provided_model_name", None) or getattr(o, "model", None) for o in recent]
    from collections import Counter
    return Counter(names).most_common(1)[0][0]


def annualize(window_cost: float, window_hours: int) -> float:
    """Project a window cost to an annual figure. Centralized so every rule
    annualizes consistently."""
    days = max(window_hours / 24, 1 / 24)
    return window_cost * (365 / days)


def savings_band(point_estimate: float, low_factor: float = 0.6, high_factor: float = 1.4) -> dict:
    """Return a {low, mid, high} confidence band around a point estimate so the
    dashboard can rank by conservative low-end and show uncertainty."""
    p = max(point_estimate, 0.0)
    return {
        "low": round(p * low_factor, 2),
        "mid": round(p, 2),
        "high": round(p * high_factor, 2),
    }


def scaled_band(base: float, low_factor: float, mid_factor: float, high_factor: float) -> dict:
    """Return a {low, mid, high} band by scaling ``base`` by explicit factors.

    Used by rules whose band is asymmetric (mid != base) — e.g. Batch-API
    discount or risk-avoidance models where the point estimate is a fraction of
    the measured base. Negative bases clamp to 0.
    """
    b = max(base, 0.0)
    return {
        "low": round(b * low_factor, 2),
        "mid": round(b * mid_factor, 2),
        "high": round(b * high_factor, 2),
    }


_TRACE_COST_ATTRS = ("total_cost", "totalCost", "calculated_total_cost", "cost", "total_cost_usd")


def trace_cost(trace) -> float:
    """Best-effort per-trace total USD cost from a Langfuse trace object.

    Returns 0.0 when no numeric cost attribute is present (e.g. mock traces in
    tests, or traces fetched without the ``metrics`` field). ``bool`` is
    explicitly excluded so a truthy flag never reads as a cost.
    """
    for attr in _TRACE_COST_ATTRS:
        val = getattr(trace, attr, None)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
    return 0.0
