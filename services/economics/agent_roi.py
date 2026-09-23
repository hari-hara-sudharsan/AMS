"""Agent ROI contracts and deterministic calculation helpers.

LLM estimates are deliberately supplied as inputs to this module.  Keeping the
math pure makes the reporting contract auditable and prevents a missing estimate
from silently becoming a fabricated ROI number.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ROIInputs:
    total_tasks: int
    successful_tasks: int
    judged_tasks: int
    observed_spend: float
    human_minutes_per_task: float | None
    market_hourly_rate: float | None


def calculate_roi(i: ROIInputs, window_days: float) -> dict:
    """Return the canonical ROI values, including safe unavailable states."""
    successful = max(0, i.successful_tasks)
    hours = successful * (i.human_minutes_per_task or 0) / 60
    value = hours * (i.market_hourly_rate or 0)
    spend = max(0.0, i.observed_spend)
    net = value - spend
    roi = (net / spend * 100) if spend > 0 and i.human_minutes_per_task is not None and i.market_hourly_rate is not None else None
    return {
        "human_value_avoided": round(value, 2) if i.human_minutes_per_task is not None and i.market_hourly_rate is not None else None,
        "human_hours_saved": round(hours, 2) if i.human_minutes_per_task is not None else None,
        "net_value": round(net, 2) if roi is not None else None,
        "roi_pct": round(roi, 2) if roi is not None else None,
        "monthly_run_rate_spend": round(spend * 30 / max(window_days, 1), 2),
        "monthly_run_rate_value": round(value * 30 / max(window_days, 1), 2) if i.human_minutes_per_task is not None and i.market_hourly_rate is not None else None,
    }


def evidence_hash(evidence: str) -> str:
    import hashlib
    return hashlib.sha256(evidence.encode("utf-8")).hexdigest()
