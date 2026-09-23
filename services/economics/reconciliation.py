"""Read-only daily reconciliation: authoritative LiteLLM accounting vs Langfuse aggregates.

This module compares the AUTHORITATIVE LiteLLM spend/token accounting (already
mirrored into Postgres ``llm_call_facts``) against Langfuse's own aggregates,
per ``project_key`` per day. It performs NO writes and changes NO serving path.
LiteLLM remains the billing-authoritative source of truth at all times; this is a
pure integrity/observability check, not a correction mechanism.

Design (from review note N3)
----------------------------
LiteLLM computes spend from the gateway price map; Langfuse infers cost from ITS
OWN frozen price map. So SPEND legitimately drifts 5-20% for custom/enterprise
model names -- spend alone is a false-alarm generator. Therefore:

* Primary integrity signal = TOKEN COUNTS (input+output). These are
  price-map-independent, so any divergence beyond ``token_tolerance`` is a genuine
  data-integrity breach.
* Spend is a SECONDARY signal with a wider tolerance. When tokens match but spend
  diverges beyond ``spend_tolerance`` we annotate ``PRICE_MAP_DRIFT`` (expected,
  not an integrity failure) rather than failing the integrity gate.

The pure :func:`reconcile` function contains all comparison logic and is fully
unit-tested with no I/O. The :func:`reconcile_project` coroutine performs the
best-effort I/O (Postgres + Langfuse) and delegates to :func:`reconcile`; a
Langfuse failure degrades the report (``None`` inputs) rather than crashing.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import sqlalchemy as sa

logger = logging.getLogger(__name__)


def _compare(
    litellm_val: float, langfuse_val: float, tolerance: float
) -> tuple[float, float | None, bool, str | None]:
    """Compare one metric. Returns (abs_diff, pct_diff, within_tolerance, breach_reason).

    Zero-baseline handling (never raises ZeroDivisionError):
      * baseline 0 and other 0  -> pct 0.0, within tolerance.
      * baseline 0 and other >0 -> pct None (undefined), not within tolerance,
        breach_reason="litellm_zero_langfuse_nonzero".
    """
    abs_diff = abs(float(langfuse_val) - float(litellm_val))
    if litellm_val == 0:
        if langfuse_val == 0:
            return 0.0, 0.0, True, None
        return abs_diff, None, False, "litellm_zero_langfuse_nonzero"
    pct = abs_diff / abs(float(litellm_val))
    return abs_diff, pct, pct <= tolerance, None


def reconcile(
    project_key: str,
    litellm_spend: float,
    litellm_input_tokens: int,
    litellm_output_tokens: int,
    litellm_count: int,
    langfuse_spend: float | None,
    langfuse_input_tokens: int | None,
    langfuse_output_tokens: int | None,
    langfuse_count: int | None,
    spend_tolerance: float = 0.05,
    token_tolerance: float = 0.0,
) -> dict:
    """Compare authoritative LiteLLM totals against Langfuse aggregates for one project/day.

    Integrity gate (``within_tolerance``) = ``tokens_match AND count_match``. Spend
    drift alone never fails the gate; it is surfaced as a ``PRICE_MAP_DRIFT``
    annotation. See module docstring for the rationale.
    """
    litellm_tokens = int(litellm_input_tokens) + int(litellm_output_tokens)

    langfuse_unavailable = (
        langfuse_spend is None
        or langfuse_input_tokens is None
        or langfuse_output_tokens is None
        or langfuse_count is None
    )

    if langfuse_unavailable:
        return {
            "project_key": project_key,
            "litellm_spend": litellm_spend,
            "langfuse_spend": None,
            "spend_abs_diff": None,
            "spend_pct_diff": None,
            "spend_within_tolerance": None,
            "litellm_tokens": litellm_tokens,
            "langfuse_tokens": None,
            "token_abs_diff": None,
            "token_pct_diff": None,
            "tokens_match": None,
            "litellm_count": litellm_count,
            "langfuse_count": None,
            "count_match": None,
            "within_tolerance": None,
            "annotations": ["LANGFUSE_UNAVAILABLE"],
            "breach_reason": None,
        }

    langfuse_tokens = int(langfuse_input_tokens) + int(langfuse_output_tokens)

    spend_abs_diff, spend_pct_diff, spend_within_tolerance, _spend_breach = _compare(
        litellm_spend, langfuse_spend, spend_tolerance
    )
    token_abs_diff, token_pct_diff, tokens_match, token_breach = _compare(
        litellm_tokens, langfuse_tokens, token_tolerance
    )
    _count_abs_diff, _count_pct_diff, count_match, count_breach = _compare(
        litellm_count, langfuse_count, token_tolerance
    )

    within_tolerance = bool(tokens_match and count_match)

    breach_reason: str | None = None
    if not within_tolerance:
        if token_breach:
            breach_reason = token_breach
        elif not tokens_match:
            breach_reason = "token_mismatch"
        elif count_breach:
            breach_reason = count_breach
        elif not count_match:
            breach_reason = "count_mismatch"

    annotations: list[str] = []
    if within_tolerance and not spend_within_tolerance:
        annotations.append("PRICE_MAP_DRIFT")

    return {
        "project_key": project_key,
        "litellm_spend": litellm_spend,
        "langfuse_spend": langfuse_spend,
        "spend_abs_diff": spend_abs_diff,
        "spend_pct_diff": spend_pct_diff,
        "spend_within_tolerance": spend_within_tolerance,
        "litellm_tokens": litellm_tokens,
        "langfuse_tokens": langfuse_tokens,
        "token_abs_diff": token_abs_diff,
        "token_pct_diff": token_pct_diff,
        "tokens_match": tokens_match,
        "litellm_count": litellm_count,
        "langfuse_count": langfuse_count,
        "count_match": count_match,
        "within_tolerance": within_tolerance,
        "annotations": annotations,
        "breach_reason": breach_reason,
    }


def _measure(normalized: dict[str, Any], measure: str, aggregation: str) -> float | None:
    """Read a Metrics V2 measure from the normalized dict, tolerating key ordering.

    The exact key format ({agg}_{measure} vs {measure}_{agg}) is validated by the
    integration suite; here we accept either. Missing measure -> None (per design).
    """
    for key in (f"{aggregation}_{measure}", f"{measure}_{aggregation}"):
        if key in normalized and normalized[key] is not None:
            return float(normalized[key])
    return None


async def reconcile_project(
    project_key: str,
    from_dt: datetime,
    to_dt: datetime,
    session: Any,
    langfuse_client: Any,
    spend_tolerance: float = 0.05,
    token_tolerance: float = 0.0,
) -> dict:
    """Best-effort reconciliation for one project over ``[from_dt, to_dt)``.

    LiteLLM side is authoritative and required (Postgres ``llm_call_facts``).
    Langfuse side is best-effort: any failure yields ``None`` inputs so the report
    degrades (LANGFUSE_UNAVAILABLE) instead of raising.
    """
    params = {"from_dt": from_dt, "to_dt": to_dt, "project_key": project_key}
    row = (await session.execute(sa.text(
        """
        SELECT COALESCE(SUM(spend_usd), 0) AS spend,
               COALESCE(SUM(input_tokens), 0) AS in_tok,
               COALESCE(SUM(output_tokens), 0) AS out_tok,
               COUNT(*) AS cnt
        FROM llm_call_facts
        WHERE start_time >= :from_dt AND start_time < :to_dt AND project_key = :project_key
        """
    ), params)).mappings().one()

    litellm_spend = float(row["spend"] or 0)
    litellm_input_tokens = int(row["in_tok"] or 0)
    litellm_output_tokens = int(row["out_tok"] or 0)
    litellm_count = int(row["cnt"] or 0)

    langfuse_spend: float | None = None
    langfuse_input_tokens: int | None = None
    langfuse_output_tokens: int | None = None
    langfuse_count: int | None = None

    try:
        from fetchers import _normalize_metrics_v2  # local import: avoid load cycles

        query = {
            "view": "observations",
            "metrics": [
                {"measure": "totalCost", "aggregation": "sum"},
                {"measure": "totalTokens", "aggregation": "sum"},
                {"measure": "count", "aggregation": "count"},
            ],
            "filters": [
                {
                    "type": "arrayOptions",
                    "column": "tags",
                    "operator": "all of",
                    "value": [f"ae.project:{project_key}"],
                }
            ],
            "fromTimestamp": from_dt.isoformat(),
            "toTimestamp": to_dt.isoformat(),
        }
        result = await langfuse_client.metrics.metrics(query=json.dumps(query))
        data = result.data if hasattr(result, "data") else result
        normalized = _normalize_metrics_v2(data)

        langfuse_spend = _measure(normalized, "totalCost", "sum")
        total_tokens = _measure(normalized, "totalTokens", "sum")
        count_val = _measure(normalized, "count", "count")

        # Langfuse Metrics V2 exposes combined totalTokens only; fold the whole
        # total into the input slot (reconcile compares input+output sums, so the
        # split is irrelevant to the token-integrity signal).
        if total_tokens is not None:
            langfuse_input_tokens = int(total_tokens)
            langfuse_output_tokens = 0
        if count_val is not None:
            langfuse_count = int(count_val)
    except Exception as exc:
        logger.warning("reconcile_project(%s): langfuse fetch failed: %s", project_key, exc)
        langfuse_spend = None
        langfuse_input_tokens = None
        langfuse_output_tokens = None
        langfuse_count = None

    return reconcile(
        project_key=project_key,
        litellm_spend=litellm_spend,
        litellm_input_tokens=litellm_input_tokens,
        litellm_output_tokens=litellm_output_tokens,
        litellm_count=litellm_count,
        langfuse_spend=langfuse_spend,
        langfuse_input_tokens=langfuse_input_tokens,
        langfuse_output_tokens=langfuse_output_tokens,
        langfuse_count=langfuse_count,
        spend_tolerance=spend_tolerance,
        token_tolerance=token_tolerance,
    )
