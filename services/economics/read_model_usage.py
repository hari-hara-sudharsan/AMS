"""Postgres read-model query paths for model-usage and unit-trend.

Replaces live-Langfuse (Metrics V2) computation for two endpoints so a *cleared*
``llm_call_facts`` table yields empty results instead of stale Langfuse data:

* ``model_usage`` — per-model cost/tokens/calls over time buckets, plus TRUE p95
  latency straight from ``llm_call_facts.duration_ms`` (the Langfuse path had to
  issue a second non-bucketed Metrics-V2 query for this).
* ``trend`` — unit-economics HEALTHY/DECAY/INSUFFICIENT_DATA over two equal
  windows, reusing ``compute.unit_trend`` verbatim.

These are per-CALL/aggregate metrics (NOT task-grouped). Return contract matches
read_model_metrics: ``None`` ONLY when ``_session_maker()`` is ``None``; a zero-row
window is a legitimate EMPTY answer.
"""
from __future__ import annotations

import json
import logging

import sqlalchemy as sa

import ingest_checkpoint
import read_model_metrics as rmm
from compute import unit_trend
from models.responses import TrendResponse

logger = logging.getLogger(__name__)


def _empty_model_usage(gran: str) -> dict:
    return {
        "granularity": gran,
        "buckets": [],
        "models": [],
        "totals": {"cost": 0.0, "tokens": 0, "calls": 0, "latencyP95": 0.0},
    }


async def model_usage(
    project: str, from_dt, to_dt, granularity: str, window_label: str | None = None,
) -> dict | None:
    """Per-model cost/tokens/calls + p95 latency, bucketed by hour/day.

    Reads the ``model_usage_series`` field that ``compute_overview_from_rollups``
    already computed and stored on the overview-v2 snapshot for
    ``(project, window_label)`` -- the same source the KPI cards read, so the
    Model Usage chart total and the KPI total agree by construction instead of
    by coincidence. No live ``llm_call_facts`` query here; the checkpoint floor
    for that facts query lives with the snapshot compute in read_model.py.
    """
    maker = rmm._session_maker()
    if maker is None:
        return None
    gran = granularity if granularity in ("hour", "day") else "day"
    label = window_label or "custom"

    async with maker() as session:
        result = await session.execute(
            sa.text(
                'SELECT payload FROM overview_metric_snapshots '
                'WHERE project_key = :project_key AND "window" = :window'
            ),
            {"project_key": project or "all", "window": label},
        )
        snap = result.mappings().first()

    if snap is None:
        return _empty_model_usage(gran)
    payload = snap["payload"] if isinstance(snap["payload"], dict) else json.loads(snap["payload"])
    series = payload.get("model_usage_series")
    if not series:
        return _empty_model_usage(gran)
    return series


async def trend(
    project: str, feature: str | None, from_ts: str, to_ts: str, from_dt, to_dt,
) -> TrendResponse | None:
    """Unit-economics trend over the window vs the equal-length prior window.

    Passes total cost/token SUMS to compute.unit_trend (same proxy the Langfuse
    path uses). A window with zero rows contributes None so unit_trend returns
    INSUFFICIENT_DATA, matching Metrics V2 returning null for an empty window.
    """
    maker = rmm._session_maker()
    if maker is None:
        return None
    scope, params = rmm._scope(project, feature)
    length = to_dt - from_dt
    comp_from_dt, comp_to_dt = from_dt - length, from_dt

    agg_sql = sa.text(f"""
        SELECT COALESCE(SUM(spend_usd), 0) AS cost,
               COALESCE(SUM(total_tokens), 0) AS tokens,
               COUNT(*) AS n
        FROM llm_call_facts
        WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
    """)
    async with maker() as session:
        # Floor BOTH the current and prior-comparison window starts to the
        # ingestion checkpoint so a cleared facts table never resurfaces pre-cutoff
        # data on either side of the trend comparison.
        from_dt = await ingest_checkpoint.floor_dt(session, from_dt)
        comp_from_dt = await ingest_checkpoint.floor_dt(session, comp_from_dt)
        cur = (await session.execute(agg_sql, {**params, "from_dt": from_dt, "to_dt": to_dt})).mappings().one()
        prev = (await session.execute(agg_sql, {**params, "from_dt": comp_from_dt, "to_dt": comp_to_dt})).mappings().one()

    cur_n = int(cur["n"] or 0)
    prev_n = int(prev["n"] or 0)
    cost_current = float(cur["cost"]) if cur_n > 0 else None
    tokens_current = int(cur["tokens"]) if cur_n > 0 else None
    cost_previous = float(prev["cost"]) if prev_n > 0 else None
    tokens_previous = int(prev["tokens"]) if prev_n > 0 else None

    metrics = unit_trend(cost_current, cost_previous, tokens_current, tokens_previous)
    return TrendResponse(
        project=project,
        feature=feature or "all",
        window_from=from_ts,
        window_to=to_ts,
        classification=metrics["classification"],
        cost_per_task_current=metrics["cost_per_task_current"],
        cost_per_task_previous=metrics["cost_per_task_previous"],
        cost_growth_pct=metrics["cost_growth_pct"],
        token_usage_current=metrics["token_usage_current"],
        token_usage_previous=metrics["token_usage_previous"],
        usage_growth_pct=metrics["usage_growth_pct"],
        truncated=False,
    )


# ---------------------------------------------------------------------------
# routing_distribution — moved off the capped Langfuse path (finding 16b)
# ---------------------------------------------------------------------------
#
# Blended per-token rates, one per tier. This endpoint only has TOTAL tokens (no
# input/output split), so each tier uses the average of its rate-card input and
# output rates:
#   tier-high  gpt-5.6-sol:   (5.00 + 15.00)/2 = $10.00/1M
#   tier-mid   gpt-5.6-terra: (2.50 + 10.00)/2 = $6.25/1M
#   tier-low   gpt-5.6-luna:  (0.15 +  0.60)/2 = $0.375/1M
#
# The Langfuse path keys this map on 'tier-frontier' / 'tier-oss', which no router
# has emitted since the tier rename — the gateway stamps tier-high/tier-mid/tier-low
# (verified against llm_call_facts.request_tags). Under the old keys tier-low fell
# through to the frontier default and therefore reported ZERO savings, i.e. the
# cheapest tier looked like it saved nothing. Keys here match what is actually
# emitted.
#
# NOTE: these constants duplicate packages/ae-contracts (the rate card). Economics
# is not yet a codegen target for it — adding one is the durable fix.
_TIER_BLENDED_PRICE_PER_TOKEN: dict[str, float] = {
    "tier-high": 10.00 / 1_000_000,
    "tier-mid": 6.25 / 1_000_000,
    "tier-low": 0.375 / 1_000_000,
    # Legacy aliases so historical rows still price correctly.
    "tier-frontier": 10.00 / 1_000_000,
    "tier-oss": 0.375 / 1_000_000,
}
_BASELINE_TIER = "tier-high"


async def routing_distribution(
    project: str, feature: str | None, from_dt, to_dt,
) -> dict | None:
    """Routing decisions + counterfactual savings from ``llm_call_facts``.

    Returns a dict of response fields, or ``None`` when the read model is
    unavailable so the caller falls back to Langfuse. A zero-row window is a
    legitimate EMPTY answer (returned, not ``None``).

    Two things this fixes versus the Langfuse path:

    1. **Source.** The Langfuse path reads ``trace.metadata['ae_routed_model']``.
       Request metadata does not reliably surface on the Langfuse trace root —
       which is exactly why gateway hook 6 promotes the routing breadcrumbs into
       TAGS (``callbacks.py``: "LiteLLM's langfuse callback reliably persists TAGS
       on the trace, while request metadata does NOT surface on the trace root").
       So that read returns nothing and every call buckets to the frontier default,
       pinning ``router_coverage_pct`` at ~0. Here we read the tag, with the
       metadata key as a COALESCE fallback for old rows — the same expression
       ``read_model.py`` already uses for tier-auto distribution.
    2. **Cap.** No 1000-record ceiling, so ``truncated`` is always ``False``.

    COUNTING SEMANTICS CHANGE: the Langfuse path counted TRACES (tasks);
    ``llm_call_facts`` counts CALLS. One task can issue many calls, so
    ``total_calls`` becomes larger and genuinely per-call — matching the field's
    name and the docstring's intent, but not numerically comparable to the old
    value for the same window.
    """
    maker = rmm._session_maker()
    if maker is None:
        return None

    scope, params = rmm._scope(project, feature)
    params.update(from_dt=from_dt, to_dt=to_dt)

    async with maker() as session:
        # Checkpoint floor is mandatory for every llm_call_facts query.
        params["from_dt"] = await ingest_checkpoint.floor_dt(session, from_dt)
        rows = (await session.execute(
            sa.text(
                f"""
                WITH calls AS (
                  SELECT
                    COALESCE(request_tags->>'ae.routed_model', metadata->>'ae_routed_model') AS routed_model,
                    COALESCE(request_tags->>'ae.router_score', metadata->>'ae_router_score') AS router_score,
                    COALESCE(total_tokens, 0) AS total_tokens,
                    COALESCE(spend_usd, 0)    AS spend_usd
                  FROM llm_call_facts
                  WHERE start_time >= :from_dt AND start_time < :to_dt AND {scope}
                    AND {rmm._COMPLETED_CALL_SQL}
                )
                SELECT routed_model,
                       count(*)                                   AS call_count,
                       SUM(total_tokens)                          AS tokens,
                       SUM(spend_usd)                             AS cost,
                       AVG(NULLIF(router_score, '')::float)       AS avg_score
                FROM calls
                GROUP BY routed_model
                """
            ),
            params,
        )).mappings().all()

    total_calls = sum(int(r["call_count"]) for r in rows)
    total_tokens = sum(int(r["tokens"] or 0) for r in rows)
    total_cost_actual = float(sum(float(r["cost"] or 0.0) for r in rows))
    # Only calls carrying a REAL routing decision count toward coverage (B8).
    routed_calls = sum(int(r["call_count"]) for r in rows if r["routed_model"])

    if total_calls == 0:
        return {
            "routing_distribution": [], "total_calls": 0, "total_cost_actual_usd": 0.0,
            "total_cost_if_frontier_usd": None, "cost_savings_usd": None,
            "cost_savings_pct": None, "router_coverage_pct": 0.0,
            "note": "No calls in window (read model).",
        }

    baseline_price = _TIER_BLENDED_PRICE_PER_TOKEN[_BASELINE_TIER]
    # B8: refuse to fabricate a counterfactual with no token basis — null, not $0.
    have_token_basis = total_tokens > 0
    total_cost_if_frontier = total_tokens * baseline_price if have_token_basis else None

    distribution = []
    for r in sorted(rows, key=lambda x: (x["routed_model"] or "tier-high")):
        model = r["routed_model"] or _BASELINE_TIER
        count = int(r["call_count"])
        tokens = int(r["tokens"] or 0)
        tier_price = _TIER_BLENDED_PRICE_PER_TOKEN.get(model, baseline_price)
        # Per-tier savings uses that tier's OWN tokens, not a window-wide average
        # per-call figure — the Langfuse path averaged tokens across all traces,
        # which mis-attributes savings when tiers have different prompt sizes.
        cost_saved = max(0.0, tokens * baseline_price - tokens * tier_price)
        distribution.append({
            "routed_to": model,
            "call_count": count,
            "cost_saved_usd": cost_saved,
            "confidence_avg": float(r["avg_score"] or 0.0),
            "pct_calls": 100.0 * count / total_calls,
        })

    if have_token_basis and total_cost_if_frontier:
        cost_savings_usd = max(0.0, total_cost_if_frontier - total_cost_actual)
        cost_savings_pct = 100.0 * cost_savings_usd / total_cost_if_frontier
    else:
        cost_savings_usd = None
        cost_savings_pct = None

    return {
        "routing_distribution": distribution,
        "total_calls": total_calls,
        "total_cost_actual_usd": total_cost_actual,
        "total_cost_if_frontier_usd": total_cost_if_frontier,
        "cost_savings_usd": cost_savings_usd,
        "cost_savings_pct": cost_savings_pct,
        "router_coverage_pct": 100.0 * routed_calls / total_calls,
        "note": None,
    }
