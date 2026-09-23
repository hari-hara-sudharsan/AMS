"""Pure compute helpers for the redesigned Attribution page.

All functions operate on already-fetched Langfuse trace objects (each exposing
.tags, .total_cost, .timestamp, and optionally a token count) so they stay
unit-testable and keep the router thin. No network calls here.

Tag model (the attribution tag set, all prefixed "ae."):
    ae.team, ae.feature, ae.environment, ae.usecase, ae.agent_name, ae.user_segment
plus ae.project which is always the query filter.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, Iterable, Optional

# Break-down dimension -> tag prefix. Order defines display order.
DIMENSIONS: dict[str, str] = {
    "team": "ae.team",
    "feature": "ae.feature",
    "environment": "ae.environment",
    "user_segment": "ae.user_segment",
    "agent_name": "ae.agent_name",
    "usecase": "ae.usecase",
}

# Tags that gate "fully attributed" / chargeback-ready. Excludes ae.project
# (always the filter) and ae.user_segment (optional, newly added — must not
# retroactively block all existing traffic).
CORE_ATTR_DIMENSIONS: tuple[str, ...] = (
    "team",
    "feature",
    "environment",
    "agent_name",
    "usecase",
)

# All break-down dimensions, used for compliance coverage cards (includes the
# optional user_segment so its adoption is visible).
COMPLIANCE_DIMENSIONS: tuple[str, ...] = tuple(DIMENSIONS.keys())

# Human labels for the unattributable ledger / agent gate.
DIMENSION_LABELS: dict[str, str] = {
    "team": "Team",
    "feature": "Feature",
    "environment": "Environment",
    "user_segment": "User Segment",
    "agent_name": "Agent Name",
    "usecase": "Usecase",
}

_UNTAGGED = "untagged"


def extract_tag(tags: Iterable[Any], prefix: str) -> Optional[str]:
    """Return value from a 'prefix:value' tag, or None if absent/empty."""
    full = f"{prefix}:"
    for tag in tags or []:
        if isinstance(tag, str) and tag.startswith(full):
            val = tag[len(full):]
            return val or None
    return None


def trace_cost(trace: Any) -> float:
    return float(getattr(trace, "total_cost", 0) or 0)


def trace_id(trace: Any) -> str:
    return str(getattr(trace, "id", "") or "")


def trace_tokens(trace: Any) -> int:
    """Best-effort total-token count read directly off the trace (0 if absent).

    Note: trace.list(fields="core,metrics") usually does NOT populate token
    usage, so callers that need real token counts should pass a tokens_by_id
    map sourced from GENERATION observations (see breakdown_for_dimension).
    """
    for attr in ("total_tokens", "totalTokens"):
        val = getattr(trace, attr, None)
        if val:
            try:
                return int(val)
            except (TypeError, ValueError):
                continue
    # Some SDK versions expose usage under .usage / .calculated_total_tokens
    usage = getattr(trace, "usage", None)
    if usage is not None:
        for attr in ("total", "total_tokens"):
            val = getattr(usage, attr, None)
            if val:
                try:
                    return int(val)
                except (TypeError, ValueError):
                    continue
    return 0


def trace_tags(trace: Any) -> list:
    return getattr(trace, "tags", None) or []


def _badge(cost_per_task: float, task_count: int,
           median_cpt: float, median_tasks: float) -> Optional[str]:
    """Derive a HIGH_COST_TASK / HIGH_VOLUME badge vs cohort medians."""
    if median_cpt > 0 and cost_per_task >= 2.0 * median_cpt:
        return "HIGH_COST_TASK"
    if median_tasks > 0 and task_count >= 2.0 * median_tasks:
        return "HIGH_VOLUME"
    return None


def breakdown_for_dimension(
    traces: list[Any],
    dim: str,
    prev_spend_by_value: Optional[dict[str, float]] = None,
    tokens_by_id: Optional[dict[str, int]] = None,
) -> list[dict]:
    """Aggregate traces by one dimension into ranked break-down rows.

    Missing tag values are grouped under 'untagged'. mom_pct is computed when
    prev_spend_by_value (equal-length prior window) is provided. tokens_by_id
    (trace_id -> total tokens) supplies real per-task token counts.
    """
    prefix = DIMENSIONS[dim]
    agg: dict[str, dict] = defaultdict(lambda: {"spend": 0.0, "tasks": 0, "tokens": 0})
    for tr in traces:
        value = extract_tag(trace_tags(tr), prefix) or _UNTAGGED
        a = agg[value]
        a["spend"] += trace_cost(tr)
        a["tasks"] += 1
        a["tokens"] += tokens_by_id.get(trace_id(tr), 0) if tokens_by_id else trace_tokens(tr)

    total_spend = sum(a["spend"] for a in agg.values())
    cpts = [a["spend"] / a["tasks"] for a in agg.values() if a["tasks"] > 0]
    task_counts = [a["tasks"] for a in agg.values() if a["tasks"] > 0]
    median_cpt = median(cpts) if cpts else 0.0
    median_tasks = median(task_counts) if task_counts else 0.0

    rows: list[dict] = []
    for value, a in agg.items():
        tasks = a["tasks"]
        cpt = a["spend"] / tasks if tasks > 0 else 0.0
        avg_tokens = a["tokens"] / tasks if tasks > 0 else 0.0
        mom: Optional[float] = None
        if prev_spend_by_value is not None:
            prev = prev_spend_by_value.get(value, 0.0)
            if prev > 0:
                mom = round((a["spend"] - prev) / prev * 100, 1)
        rows.append({
            "tag_value": value,
            "spend_usd": round(a["spend"], 6),
            "pct_of_total": round(a["spend"] / total_spend * 100, 1) if total_spend > 0 else 0.0,
            "task_count": tasks,
            "cost_per_task": round(cpt, 6),
            "avg_tokens_per_task": round(avg_tokens, 1),
            "mom_pct": mom,
            "badge": _badge(cpt, tasks, median_cpt, median_tasks),
        })
    rows.sort(key=lambda r: r["spend_usd"], reverse=True)
    return rows


def spend_by_value(traces: list[Any], dim: str) -> dict[str, float]:
    """{tag_value: spend} for one dimension (used for MoM prior window)."""
    prefix = DIMENSIONS[dim]
    out: dict[str, float] = defaultdict(float)
    for tr in traces:
        value = extract_tag(trace_tags(tr), prefix) or _UNTAGGED
        out[value] += trace_cost(tr)
    return dict(out)


def heatmap(traces: list[Any], row_dim: str = "team", col_dim: str = "usecase",
            max_rows: int = 8, max_cols: int = 8) -> dict:
    """Cross-dimension spend + cost/task matrix (top rows/cols by spend)."""
    row_prefix = DIMENSIONS[row_dim]
    col_prefix = DIMENSIONS[col_dim]
    cell: dict[tuple[str, str], dict] = defaultdict(lambda: {"spend": 0.0, "tasks": 0})
    row_spend: dict[str, float] = defaultdict(float)
    col_spend: dict[str, float] = defaultdict(float)

    for tr in traces:
        r = extract_tag(trace_tags(tr), row_prefix)
        c = extract_tag(trace_tags(tr), col_prefix)
        if r is None or c is None:
            continue
        cost = trace_cost(tr)
        cell[(r, c)]["spend"] += cost
        cell[(r, c)]["tasks"] += 1
        row_spend[r] += cost
        col_spend[c] += cost

    rows = [r for r, _ in sorted(row_spend.items(), key=lambda x: x[1], reverse=True)][:max_rows]
    cols = [c for c, _ in sorted(col_spend.items(), key=lambda x: x[1], reverse=True)][:max_cols]

    spend_grid: list[list[float]] = []
    cpt_grid: list[list[Optional[float]]] = []
    for r in rows:
        spend_row: list[float] = []
        cpt_row: list[Optional[float]] = []
        for c in cols:
            d = cell.get((r, c))
            if d and d["tasks"] > 0:
                spend_row.append(round(d["spend"], 6))
                cpt_row.append(round(d["spend"] / d["tasks"], 6))
            else:
                spend_row.append(0.0)
                cpt_row.append(None)
        spend_grid.append(spend_row)
        cpt_grid.append(cpt_row)

    return {"rows": rows, "cols": cols, "spend": spend_grid, "cost_per_task": cpt_grid}


def is_fully_attributed(tags: Iterable[Any]) -> bool:
    """True when a trace carries every core attribution tag (excl. user_segment)."""
    tag_list = list(tags or [])
    return all(extract_tag(tag_list, DIMENSIONS[d]) is not None for d in CORE_ATTR_DIMENSIONS)


def missing_attr_dimensions(tags: Iterable[Any]) -> list[str]:
    """Which core attribution dimensions are absent on a trace (dimension keys)."""
    tag_list = list(tags or [])
    return [d for d in CORE_ATTR_DIMENSIONS if extract_tag(tag_list, DIMENSIONS[d]) is None]


def chargeback_status(attribution_pct: float) -> str:
    if attribution_pct >= 90.0:
        return "ready"
    if attribution_pct >= 80.0:
        return "partial"
    return "blocked"
