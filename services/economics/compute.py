"""Pure computation functions for AEP Economics Service.

All functions are synchronous, stateless, and side-effect-free.
Input: raw data from fetchers.py (TraceWithDetails lists, score dicts, etc.)
Output: dicts matching the shapes expected by models/responses.py

Percentile computation uses stdlib statistics.quantiles() — no numpy needed.
  statistics.quantiles(values, n=100, method="inclusive")
  Index mapping: P50 = qs[49], P95 = qs[94], P99 = qs[98]

IMPORTANT: statistics.quantiles() raises StatisticsError for empty list.
Always guard with len(values) == 0 check before calling.
"""
from __future__ import annotations

from statistics import quantiles
from typing import Any, Literal, Optional


def _compute_percentiles(values: list[float]) -> dict[str, Optional[float]]:
    """Return P50/P95/P99/max for a list of non-negative floats.

    Returns all None if values is empty.
    For a single-element list, all percentiles equal that value.
    """
    if not values:
        return {"p50": None, "p95": None, "p99": None, "max": None}
    if len(values) == 1:
        v = values[0]
        return {"p50": v, "p95": v, "p99": v, "max": v}
    qs = quantiles(values, n=100, method="inclusive")
    return {
        "p50": qs[49],
        "p95": qs[94],
        "p99": qs[98],
        "max": max(values),
    }


def cost_per_task(traces: list[Any]) -> dict[str, Any]:
    """AN-01: sum(trace.total_cost) / count(distinct traces).

    Args:
        traces: List[TraceWithDetails] from fetch_traces().
                Each trace must have .total_cost (float | None).

    Returns dict with keys:
        cost_per_task_usd: float | None  (null when no traces)
        total_cost_usd: float
        task_count: int
    """
    if not traces:
        return {
            "cost_per_task_usd": None,
            "total_cost_usd": 0.0,
            "task_count": 0,
        }

    costs = [float(t.total_cost) for t in traces if t.total_cost is not None]
    total_cost = sum(costs)
    task_count = len(traces)

    return {
        "cost_per_task_usd": total_cost / task_count if task_count > 0 else None,
        "total_cost_usd": total_cost,
        "task_count": task_count,
    }


def cost_per_outcome(
    traces: list[Any],
    outcome_trace_ids: set[str],
) -> dict[str, Any]:
    """AN-02: cost_per_outcome for traces with passing outcome score.

    Args:
        traces: List[TraceWithDetails] from fetch_traces().
        outcome_trace_ids: Set of trace IDs that have outcome score >= threshold
                           (from fetch_outcome_scores()).

    Returns dict with keys:
        cost_per_outcome_usd: float | None  (null when outcome_trace_ids is empty)
        successful_task_count: int
        total_cost_usd_successful: float
        note: str | None  (explains null)

    D-09: null is the clean absence signal. Dashboard and Action-Item Engine
    must handle null cost_per_outcome_usd without treating it as zero.
    """
    if not outcome_trace_ids:
        return {
            "cost_per_outcome_usd": None,
            "successful_task_count": 0,
            "total_cost_usd_successful": 0.0,
            "note": "no outcome scores in window",
        }

    # Filter traces to those with a passing outcome score
    successful = [
        t for t in traces
        if t.id in outcome_trace_ids and t.total_cost is not None
    ]
    total_cost = sum(float(t.total_cost) for t in successful)
    count = len(successful)

    return {
        "cost_per_outcome_usd": total_cost / count if count > 0 else None,
        "successful_task_count": count,
        "total_cost_usd_successful": total_cost,
        "note": None,
    }


def tail_risk(
    traces: list[Any],
    guardrail_breached: bool,
    tail_ratio_threshold: float = 10.0,
) -> dict[str, Any]:
    """AN-03: Compute P50/P95/P99/max per-task cost and tail ratio.

    Args:
        traces: List[TraceWithDetails] from fetch_traces().
        guardrail_breached: True if any trace in window has guardrail_breach score.
        tail_ratio_threshold: Alert threshold for P99/P50 ratio (D-10 default 10.0).

    Returns dict with tail-risk fields matching TailRiskResponse.

    tail_ratio = p99 / p50.
    tail_alert = True when (tail_ratio > tail_ratio_threshold) OR guardrail_breached.
    tail_ratio is None when p50 is 0.0 or None (avoid division by zero).

    p99_iterations: Phase 1 SDK does not write a structured iteration count
    to Langfuse metadata, so this is None unless trace metadata contains
    "ae.iterations" key. Future SDK versions may populate this.
    """
    costs = [float(t.total_cost) for t in traces if t.total_cost is not None]
    pct = _compute_percentiles(costs)

    # tail_ratio = p99 / p50, guarded against zero/null denominator
    p50 = pct["p50"]
    p99 = pct["p99"]
    if p50 is not None and p50 > 0.0 and p99 is not None:
        tail_ratio = p99 / p50
    else:
        tail_ratio = None

    tail_alert = (
        (tail_ratio is not None and tail_ratio > tail_ratio_threshold)
        or guardrail_breached
    )

    # Extract p99 iterations from trace tags (ae.iterations:N) or metadata.
    # _baggage.py emits ae.iterations:N as a tag on every LLM call. Since multiple
    # calls share the same trace_id, Langfuse merges tags so the trace carries
    # "ae.iterations:1", "ae.iterations:2", etc. — we take the MAX as total calls.
    iteration_counts: list[int] = []
    for t in traces:
        # Primary path: read from tags (fetch_traces always returns tags)
        iter_vals = [
            int(tag.split(":", 1)[1])
            for tag in (getattr(t, "tags", None) or [])
            if isinstance(tag, str) and tag.startswith("ae.iterations:")
            and tag.split(":", 1)[1].isdigit()
        ]
        if iter_vals:
            iteration_count = max(iter_vals)
            if iteration_count > 1:
                iteration_counts.append(iteration_count)
            continue
        # Fallback: legacy path via trace metadata (deep fetch only)
        meta = getattr(t, "metadata", None) or {}
        if isinstance(meta, dict) and "ae.iterations" in meta:
            try:
                iteration_count = int(meta["ae.iterations"])
                if iteration_count > 1:
                    iteration_counts.append(iteration_count)
            except (ValueError, TypeError):
                pass

    p99_iterations: Optional[int] = None
    if iteration_counts:
        iter_pct = _compute_percentiles([float(i) for i in iteration_counts])
        p99_val = iter_pct["p99"]
        if p99_val is not None:
            p99_iterations = int(p99_val)

    retry_counts: list[int] = []
    for t in traces:
        retry_vals = [
            int(tag.split(":", 1)[1])
            for tag in (getattr(t, "tags", None) or [])
            if isinstance(tag, str) and tag.startswith("ae.retries:")
            and tag.split(":", 1)[1].isdigit()
        ]
        if retry_vals:
            retry_count = max(retry_vals)
            if retry_count > 0:
                retry_counts.append(retry_count)

    p99_retries: Optional[int] = None
    if retry_counts:
        retry_pct = _compute_percentiles([float(i) for i in retry_counts])
        retry_val = retry_pct["p99"]
        if retry_val is not None:
            p99_retries = int(retry_val)

    return {
        "p50_cost_usd": pct["p50"],
        "p95_cost_usd": pct["p95"],
        "p99_cost_usd": pct["p99"],
        "max_cost_usd": pct["max"],
        "tail_ratio": tail_ratio,
        "p99_iterations": p99_iterations,
        "p99_retries": p99_retries,
        "tail_alert": tail_alert,
        "guardrail_alert": guardrail_breached,
        "task_count": len(traces),
        "note": None if iteration_counts else "p99_iterations unavailable: ae.iterations tag not found in traces (re-run demo with updated SDK)",
    }


def unit_trend(
    cost_current: Optional[float],
    cost_previous: Optional[float],
    tokens_current: Optional[int],
    tokens_previous: Optional[int],
) -> dict[str, Any]:
    """AN-04: Classify unit-economics trend as HEALTHY, DECAY, or INSUFFICIENT_DATA.

    REQUIREMENTS.md §6.4 definitions:
      HEALTHY: cost growth not outpacing usage growth (cost_growth <= usage_growth)
               while usage is growing. Cost-per-token is stable or falling.
      DECAY:   cost growth outpacing usage growth (cost_growth > usage_growth).
    INSUFFICIENT_DATA: either window has no data (null cost or tokens).

    Note: uses total cost sum as proxy for cost-per-outcome when outcome scores
    are unavailable. A future version of this endpoint may fetch outcome scores
    directly; this proxy is documented in the response note field.

    Args:
        cost_current: sum of costs in the current window (from Metrics V2).
        cost_previous: sum of costs in the comparison window.
        tokens_current: sum of totalTokens in the current window.
        tokens_previous: sum of totalTokens in the comparison window.

    Growth rates are percentages: (current - previous) / previous * 100.
    Returns None for growth rates when previous is 0 or None.
    """
    # INSUFFICIENT_DATA when we can't compare
    if any(v is None for v in [cost_current, cost_previous, tokens_current, tokens_previous]):
        return {
            "classification": "INSUFFICIENT_DATA",
            "cost_per_task_current": cost_current,
            "cost_per_task_previous": cost_previous,
            "cost_growth_pct": None,
            "token_usage_current": tokens_current,
            "token_usage_previous": tokens_previous,
            "usage_growth_pct": None,
        }

    # Compute growth rates
    def growth_pct(current: float, previous: float) -> Optional[float]:
        if previous == 0:
            return None
        return (current - previous) / previous * 100.0

    cost_growth = growth_pct(float(cost_current), float(cost_previous))
    usage_growth = growth_pct(float(tokens_current), float(tokens_previous))

    # DECAY = cost growth outpacing usage growth (§6.4 exact formula)
    # When either growth rate is None (zero previous), treat as INSUFFICIENT_DATA
    if cost_growth is None or usage_growth is None:
        classification: Literal["HEALTHY", "DECAY", "INSUFFICIENT_DATA"] = "INSUFFICIENT_DATA"
    elif cost_growth > usage_growth:
        classification = "DECAY"
    else:
        classification = "HEALTHY"

    return {
        "classification": classification,
        "cost_per_task_current": cost_current,
        "cost_per_task_previous": cost_previous,
        "cost_growth_pct": cost_growth,
        "token_usage_current": tokens_current,
        "token_usage_previous": tokens_previous,
        "usage_growth_pct": usage_growth,
    }
