"""Model and routing mix: which models served traffic, tier landing, compression coverage.

Endpoints (mounted under /metrics by routers/metrics.py):
  GET /model-usage
  GET /model-distribution
  GET /routing-distribution
  GET /tier-auto-distribution
  GET /compression-stats
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time

from collections import defaultdict
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from langfuse.api import AsyncLangfuseAPI

import ingest_checkpoint
import read_model_metrics as rmm
import read_model_usage
from cache import CACHE_TTL_SECONDS, derive_window, get_cached, upsert_cache
from compute_compression import compute_compression_stats
from fetchers import fetch_traces
from main import get_langfuse
from models.responses import (
    CompressionStatsResponse,
    ModelDistributionItem,
    ModelDistributionResponse,
    RoutingDistributionItem,
    RoutingDistributionResponse,
    TierAutoDistributionResponse,
    TierAutoTierItem,
)
from read_model import parse_window

from domains._shared import (
    _SERVE_STALE_ERRORS,
    _defer_stale_refresh,
    _model_usage_cache,
    _parse_ts,
    _register_bg_task,
    cached_metric,
)


logger = logging.getLogger(__name__)
router = APIRouter()

# ── Model Usage chart (Langfuse-direct, cached) ──────────────────────────────
# Cost & token usage grouped by model over time, for the overview "Model Usage"
# card. Sourced from Langfuse Metrics V2 (it carries BOTH totalCost and
# totalTokens; observations.get_many strips usage). Cached in-process with a
# short TTL so the overview hot path stays fast and resilient to Langfuse blips.
_MODEL_USAGE_TTL = float(os.environ.get("MODEL_USAGE_TTL_SECONDS", "90"))

def _pick(row: dict, *needles: str):
    """Find the first row value whose key contains all needles (case-insensitive)."""
    for k, v in row.items():
        kl = k.lower()
        if all(n in kl for n in needles):
            return v
    return None

def _normalize_model_usage_rows(
    rows: list, granularity: str, p95_by_model: dict[str, float] | None = None
) -> dict:
    """Turn Metrics-V2 rows into {buckets, models:[{model,cost,tokens,calls,latencyP95,series}], totals}.

    Defensive about key names (sum_totalCost vs totalCost_sum, time/date/bucket)
    so it tolerates Langfuse response-shape variation. Cost/tokens/calls are
    additive (summed across buckets); latencyP95 is a percentile, so per-bucket
    values come from the row data while per-model and grand totals are taken from
    the non-bucketed ``p95_by_model`` map ('' key holds the grand p95).
    """
    p95_by_model = p95_by_model or {}
    by_model: dict[str, dict] = {}
    buckets: set = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        model = _pick(row, "providedmodelname") or _pick(row, "model") or "unknown"
        cost = float(_pick(row, "totalcost") or 0)
        tokens = float(_pick(row, "totaltokens") or 0)
        calls = float(_pick(row, "count") or 0)
        lat = _pick(row, "latency")
        lat = float(lat) if lat is not None else 0.0
        ts = _pick(row, "time") or _pick(row, "date") or _pick(row, "bucket") or "all"
        ts = str(ts)
        buckets.add(ts)
        m = by_model.setdefault(
            str(model),
            {"model": str(model), "cost": 0.0, "tokens": 0.0, "calls": 0.0, "series": {}},
        )
        m["cost"] += cost
        m["tokens"] += tokens
        m["calls"] += calls
        pt = m["series"].setdefault(
            ts, {"ts": ts, "cost": 0.0, "tokens": 0.0, "calls": 0.0, "latencyP95": 0.0}
        )
        pt["cost"] += cost
        pt["tokens"] += tokens
        pt["calls"] += calls
        # p95 is non-additive; keep the max seen for a (model, bucket) pair.
        pt["latencyP95"] = max(pt["latencyP95"], lat)
    ordered = sorted(buckets)
    models = []
    for m in sorted(by_model.values(), key=lambda x: x["cost"], reverse=True):
        empty = {"ts": "", "cost": 0.0, "tokens": 0.0, "calls": 0.0, "latencyP95": 0.0}
        models.append({
            "model": m["model"],
            # Retain source precision so the model subtotal can reconcile to
            # Total Spend; the dashboard formats monetary values for display.
            "cost": m["cost"],
            "tokens": int(m["tokens"]),
            "calls": int(m["calls"]),
            "latencyP95": round(float(p95_by_model.get(m["model"], 0.0)), 2),
            "series": [m["series"].get(b, {**empty, "ts": b}) for b in ordered],
        })
    return {
        "granularity": granularity,
        "buckets": ordered,
        "models": models,
        "totals": {
            "cost": sum(m["cost"] for m in models),
            "tokens": int(sum(m["tokens"] for m in models)),
            "calls": int(sum(m["calls"] for m in models)),
            "latencyP95": round(float(p95_by_model.get("", 0.0)), 2),
        },
    }

async def _compute_model_usage(
    client: AsyncLangfuseAPI, project: str, from_dt: datetime, to_dt: datetime, granularity: str
) -> dict:
    from fetchers import _call_with_retry, _langfuse_semaphore  # noqa: PLC0415

    # No type filter: restricting to GENERATION excluded EMBEDDING observations
    # (the semantic cache's azure/text-embedding-3-large lookup, billed on every
    # request) from this breakdown while litellm_spend_logs (Total Spend on the
    # Overview page) includes them — causing Model Usage's total to permanently
    # undercount vs. the KPI card by the embedding spend, regardless of window.
    # Querying all observation types keeps the two totals reconciled; non-cost
    # types (e.g. SPAN) just land in an "unknown"/zero-cost bucket, harmlessly.
    filters: list[dict] = []
    if project and project != "all":
        filters.insert(0, {
            "type": "arrayOptions", "column": "tags", "operator": "all of",
            "value": [f"ae.project:{project}"],
        })
    base = {
        "view": "observations",
        "dimensions": [{"field": "providedModelName"}],
        "metrics": [
            {"measure": "totalCost", "aggregation": "sum"},
            {"measure": "totalTokens", "aggregation": "sum"},
            {"measure": "count", "aggregation": "count"},
            {"measure": "latency", "aggregation": "p95"},
        ],
        "filters": filters,
        "fromTimestamp": from_dt.isoformat(),
        "toTimestamp": to_dt.isoformat(),
    }

    async def _run(query: dict):
        async with _langfuse_semaphore:
            resp = await _call_with_retry(
                lambda q=query: client.metrics.metrics(query=json.dumps(q)),
                label=f"model-usage(project={project})",
            )
        return resp.data if hasattr(resp, "data") else resp

    # Non-bucketed per-model query supplies TRUE per-model p95 (latency is a
    # percentile and can't be summed across time buckets). The '' key holds the
    # grand p95 across all models. Best-effort: an empty map just yields 0 p95.
    p95_by_model: dict[str, float] = {}
    try:
        flat_rows = await _run(base)
        for row in flat_rows or []:
            if not isinstance(row, dict):
                continue
            model = _pick(row, "providedmodelname") or _pick(row, "model") or "unknown"
            lat = _pick(row, "latency")
            if lat is not None:
                p95_by_model[str(model)] = float(lat)
        try:
            grand = await _run({**base, "dimensions": []})
            for row in grand or []:
                if isinstance(row, dict):
                    lat = _pick(row, "latency")
                    if lat is not None:
                        p95_by_model[""] = float(lat)
                        break
        except Exception as exc:  # noqa: BLE001
            logger.debug("model-usage grand p95 query failed (project=%s): %s", project, exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("model-usage per-model p95 query failed (project=%s): %s", project, exc)

    # Try the time-bucketed query first (gives the line-over-time); fall back to
    # per-model totals (single bucket) if the time dimension isn't accepted.
    for query in ({**base, "timeDimension": {"granularity": granularity}}, base):
        try:
            rows = await _run(query)
            norm = _normalize_model_usage_rows(rows, granularity, p95_by_model)
            if norm["models"]:
                return norm
        except Exception as exc:  # noqa: BLE001
            logger.warning("model-usage query failed (project=%s): %s", project, exc)
    return {
        "granularity": granularity, "buckets": [], "models": [],
        "totals": {"cost": 0.0, "tokens": 0, "calls": 0, "latencyP95": 0.0},
    }

@router.get("/model-usage")
async def get_model_usage(
    project: str | None = None,
    window: str = "7d",
    from_ts: Annotated[str | None, Query(alias="from")] = None,
    to_ts: Annotated[str | None, Query(alias="to")] = None,
    granularity: str = "auto",
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> dict:
    """Cost/token usage by model over time for the overview Model Usage chart."""
    window_label, from_dt, to_dt = parse_window(window, from_ts=from_ts, to_ts=to_ts)
    proj = project or "all"
    span_hours = (to_dt - from_dt).total_seconds() / 3600.0
    gran = granularity if granularity in ("hour", "day") else ("hour" if span_hours <= 48 else "day")

    # A named 24h window moves on every request; include its explicit bounds
    # so a cached empty response cannot mask newly ingested spend.
    key = (proj, window_label, gran, from_dt, to_dt)
    now = time.monotonic()
    cached = _model_usage_cache.get(key)
    # Drop a cache entry built before the ingestion cutoff advanced (e.g. a DB
    # clear) so model-usage never serves pre-clear data during its TTL window.
    _mu_cutoff = ingest_checkpoint.get_cached_cutoff()
    if (cached and cached[0] > now
            and (_mu_cutoff is None or cached[1] >= _mu_cutoff)):
        return cached[2]
    payload = None
    if rmm.read_model_enabled():
        try:
            payload = await read_model_usage.model_usage(proj, from_dt, to_dt, gran, window_label)
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model model-usage fell back to Langfuse: %s", exc)
            payload = None
    if payload is None:
        payload = await _compute_model_usage(client, proj, from_dt, to_dt, gran)
    payload["project"] = proj
    payload["window"] = window_label
    _model_usage_cache[key] = (now + _MODEL_USAGE_TTL, datetime.now(timezone.utc), payload)
    return payload

async def _compute_model_distribution(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: str,
    to_ts: str,
    from_dt: datetime,
    to_dt: datetime,
) -> ModelDistributionResponse:
    """Compute per-model distribution from the read model (fallback: Langfuse)."""
    if rmm.read_model_enabled():
        try:
            rm = await rmm.model_distribution(project, feature, from_ts, to_ts, from_dt, to_dt)
            if rm is not None:
                return rm
        except _SERVE_STALE_ERRORS:
            # DB pool exhausted/contended -- propagate so @cached_metric can
            # serve stale cache instead of piling onto Langfuse.
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("read-model model-distribution fell back to Langfuse: %s", exc)
    traces, _ = await fetch_traces(client, project, feature, from_dt, to_dt)
    project_trace_ids: set[str] = {str(t.id) for t in traces}

    model_map: dict[str, dict] = defaultdict(lambda: {"call_count": 0, "cost_usd": 0.0})
    obs_seen = 0
    cursor: str | None = None
    _OBS_PAGE = 100
    _OBS_CAP = 1000

    while obs_seen < _OBS_CAP:
        try:
            result = await client.observations.get_many(
                type="GENERATION",
                from_start_time=from_dt,
                to_start_time=to_dt,
                fields="core,model,usage",
                limit=_OBS_PAGE,
                cursor=cursor,
            )
        except Exception:
            break

        for obs in result.data:
            trace_id = str(getattr(obs, "trace_id", "") or "")
            if trace_id not in project_trace_ids:
                continue
            model = getattr(obs, "provided_model_name", None) or "unknown"
            cost = float(getattr(obs, "total_cost", None) or 0)
            model_map[model]["call_count"] += 1
            model_map[model]["cost_usd"] += cost

        obs_seen += len(result.data)
        cursor = getattr(result.meta, "cursor", None)
        if not cursor or len(result.data) < _OBS_PAGE:
            break

    total_calls = sum(v["call_count"] for v in model_map.values())
    models = [
        ModelDistributionItem(
            model=model,
            call_count=data["call_count"],
            cost_usd=round(data["cost_usd"], 2),
            pct_calls=round(data["call_count"] / total_calls * 100, 1) if total_calls > 0 else 0.0,
        )
        for model, data in sorted(model_map.items(), key=lambda x: x[1]["cost_usd"], reverse=True)
    ]
    return ModelDistributionResponse(
        project=project,
        window_from=from_ts,
        window_to=to_ts,
        models=models,
    )

@router.get("/model-distribution", response_model=ModelDistributionResponse)
async def get_model_distribution(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> ModelDistributionResponse:
    """Per-model call count and cost distribution for the project.

    Fetches GENERATION observations in the time window, cross-references with
    project trace IDs to enforce project scoping, then groups by model.
    Capped at 1000 observations to match trace fetch cap.

    Serve-stale: returns cached row immediately when fresh (<24h); serves
    stale row and schedules a background refresh when aged (>=24h).
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")
    feat_key = feature or ""
    window = derive_window(from_dt, to_dt)

    payload, age = await get_cached(project, feat_key, "model-distribution", window)

    if payload is not None and age is not None and age < CACHE_TTL_SECONDS:
        return ModelDistributionResponse(**payload)

    if payload is not None and age is not None and age >= CACHE_TTL_SECONDS:
        async def _refresh():
            await _defer_stale_refresh()
            try:
                resp = await _compute_model_distribution(
                    client, project, feature, from_ts, to_ts, from_dt, to_dt
                )
                await upsert_cache(project, feat_key, "model-distribution", window, resp.model_dump(mode="json"))
            except Exception as exc:
                logger.warning("bg refresh model-distribution(%s/%s/%s): %s", project, feat_key, window, exc)

        _register_bg_task(asyncio.create_task(_refresh()))
        return ModelDistributionResponse(**payload)

    response = await _compute_model_distribution(client, project, feature, from_ts, to_ts, from_dt, to_dt)
    await upsert_cache(project, feat_key, "model-distribution", window, response.model_dump(mode="json"))
    return response

@router.get("/routing-distribution", response_model=RoutingDistributionResponse)
async def get_routing_distribution(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> RoutingDistributionResponse:
    """Wave 1: GET /metrics/routing-distribution — routing decisions and cost savings.

    Returns actual routing distribution from ae.routed_model span attributes,
    with projected cost savings from routing to weaker models vs tier-frontier baseline.

    feature omitted = aggregate across all features for project.
    Fetches all traces (up to 1000) matching (project, [feature], window).
    Returns truncated=True if the 1000-trace cap was hit.

    Routing coverage: percentage of traces with ae.routed_model tag.
    Target: 100% (all traces should have routing decision from RouteLLM hook).

    Cost savings: estimated using a BLENDED (input+output average) approximation
    of the canonical rate card. This endpoint only has TOTAL tokens (no per-direction
    input/output split), so each tier uses one blended $/token derived from the
    average of its model's input and output rates:
      - tier-frontier: $0.010 / 1K tokens (gpt-5.6-sol; blended (5.00+15.00)/2 = $10.00/1M)
      - tier-mid: $0.00625 / 1K tokens (gpt-5.6-terra; blended (2.50+10.00)/2 = $6.25/1M)
      - tier-oss: $0.000375 / 1K tokens (gpt-5.6-luna; blended (0.15+0.60)/2 = $0.375/1M)
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    # Read model FIRST (functional-gaps finding 16b). Two reasons, not one:
    #   * no 1000-record scan ceiling, so `truncated` is always False; and
    #   * it reads the routing TAGS the gateway actually emits. The Langfuse path
    #     below reads trace.metadata['ae_routed_model'], which per the gateway's own
    #     comment does NOT surface on the trace root — that is why hook 6 promotes
    #     the breadcrumbs into tags. Verified against llm_call_facts: 5,254 rows
    #     carry ae.routed_model while metadata is '{}' on every row.
    # Langfuse stays as the fallback for a DB-less environment or
    # ECONOMICS_METRICS_SOURCE=langfuse.
    if rmm.read_model_enabled():
        rm = await read_model_usage.routing_distribution(project, feature, from_dt, to_dt)
        if rm is not None:
            return RoutingDistributionResponse(
                project=project, feature=feature,
                window_from=from_ts, window_to=to_ts,
                truncated=False, **rm,
            )

    traces, truncated = await fetch_traces(client, project, feature, from_dt, to_dt)

    # Extract routing decisions from trace.output (structured metadata)
    # Langfuse stores custom span attributes in trace.output.traceData
    routing_calls: dict[str, int] = defaultdict(int)  # model -> count
    routing_confidence: dict[str, list[float]] = defaultdict(list)  # model -> [confidences]
    routed_traces = 0
    total_cost_actual = 0.0

    for trace in traces:
        # Parse routing metadata from trace. The production quality router (gateway
        # hook 5, AEPQualityRouter) writes ae_route_mode / ae_routed_model /
        # ae_router_score into request METADATA, which LiteLLM's langfuse callback
        # persists on the trace metadata. The legacy RouteLLM logger wrote
        # ae_routed_model / ae_router_confidence into litellm_params, which surfaced
        # under trace.output.generation — kept as a fallback for old traces.
        output = trace.output or {}
        generation = output.get("generation") or {}
        trace_meta = getattr(trace, "metadata", None) or {}
        if not isinstance(trace_meta, dict):
            trace_meta = {}

        # B8: only count a trace toward router coverage if it carries a REAL
        # routing decision (ae_routed_model present). Defaulting missing traffic
        # to "tier-frontier" and counting it made coverage always read 100%.
        decided_model = trace_meta.get("ae_routed_model") or generation.get("ae_routed_model")
        raw_confidence = (
            trace_meta.get("ae_router_score")           # production router
            or generation.get("ae_router_confidence")   # legacy RouteLLM logger
            or 0.0
        )
        try:
            router_confidence = float(raw_confidence)
        except (TypeError, ValueError):
            router_confidence = 0.0
        model_bucket = decided_model or "tier-frontier"

        routing_calls[model_bucket] += 1
        routing_confidence[model_bucket].append(router_confidence)
        if decided_model is not None:
            routed_traces += 1
        total_cost_actual += trace.total_cost or 0.0

    # Tier pricing (baseline for savings calculation).
    # These are a BLENDED approximation: this endpoint only has TOTAL tokens (no
    # per-direction split), so each tier uses the average of its model's canonical
    # input and output rates from the rate card:
    #   tier-frontier gpt-5.6-sol:   (5.00 + 15.00)/2 = $10.00/1M  = $0.010/1K
    #   tier-mid      gpt-5.6-terra: (2.50 + 10.00)/2 = $6.25/1M   = $0.00625/1K
    #   tier-oss      gpt-5.6-luna:  (0.15 + 0.60)/2  = $0.375/1M  = $0.000375/1K
    TIER_FRONTIER_PRICE = 0.010 / 1000
    TIER_MID_PRICE = 0.00625 / 1000
    TIER_OSS_PRICE = 0.000375 / 1000

    # B8: use REAL token counts only. Previously, when telemetry carried no token
    # counts (the common OTel/LiteLLM case), tokens were back-derived from cost as
    # cost / frontier_price — which makes total_cost_if_frontier == total_cost_actual
    # by construction, so savings was ALWAYS exactly $0. We refuse to fabricate:
    # with no token basis, savings is reported as null (unknown), not $0.
    total_tokens_real = sum(getattr(t, 'total_tokens', None) or 0 for t in traces)
    have_token_basis = total_tokens_real > 0
    total_tokens_estimated = total_tokens_real  # kept for per-item proportioning

    # Counterfactual cost if all calls went to tier-frontier — only when grounded.
    total_cost_if_frontier = (
        total_tokens_real * TIER_FRONTIER_PRICE if have_token_basis else None
    )

    # Build routing distribution response
    distribution: list[RoutingDistributionItem] = []
    for model in sorted(routing_calls.keys()):
        count = routing_calls[model]
        confidences = routing_confidence[model]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0

        # Estimate cost savings per call based on tier
        tier_price = {
            "tier-frontier": TIER_FRONTIER_PRICE,
            "tier-mid": TIER_MID_PRICE,
            "tier-oss": TIER_OSS_PRICE,
        }.get(model, TIER_FRONTIER_PRICE)

        avg_tokens_per_call = total_tokens_estimated / len(traces) if traces else 0
        cost_per_call_routed = avg_tokens_per_call * tier_price
        cost_per_call_frontier = avg_tokens_per_call * TIER_FRONTIER_PRICE
        cost_saved_per_call = max(0.0, cost_per_call_frontier - cost_per_call_routed)

        distribution.append(
            RoutingDistributionItem(
                routed_to=model,
                call_count=count,
                cost_saved_usd=cost_saved_per_call * count,
                confidence_avg=avg_confidence,
                pct_calls=100.0 * count / len(traces) if traces else 0.0,
            )
        )

    # Calculate total cost savings — only when we have a real token basis.
    if have_token_basis and total_cost_if_frontier:
        cost_savings_usd = max(0.0, total_cost_if_frontier - total_cost_actual)
        cost_savings_pct = 100.0 * cost_savings_usd / total_cost_if_frontier
    else:
        cost_savings_usd = None
        cost_savings_pct = None
    router_coverage_pct = 100.0 * routed_traces / len(traces) if traces else 0.0

    return RoutingDistributionResponse(
        project=project,
        feature=feature,
        window_from=from_ts,
        window_to=to_ts,
        routing_distribution=distribution,
        total_calls=len(traces),
        total_cost_actual_usd=total_cost_actual,
        total_cost_if_frontier_usd=total_cost_if_frontier,
        cost_savings_usd=cost_savings_usd,
        cost_savings_pct=cost_savings_pct,
        router_coverage_pct=router_coverage_pct,
        truncated=truncated,
        note=(
            "Routing decisions from RouteLLM hook. Cost savings computed from real "
            "token counts; null when telemetry carries no token counts (not $0)."
            if have_token_basis else
            "Cost savings unavailable: telemetry carried no token counts for this window."
        ),
    )

# Maps concrete provider models -> tier alias, mirroring the tier definitions in
# services/gateway/proxy_config.yaml (Gemini, local dev) and
# proxy_config.remote.yaml (Azure, deployed VM). Used ONLY for fallback tier-auto
# calls (no ae_routed_model decision) where the ae.model trace tag carries the
# resolved model. Substring match, most-specific first.
_MODEL_TO_TIER: tuple[tuple[str, str], ...] = (
    ("gpt-5.6-luna", "tier-low"),
    ("gpt-5.6-terra", "tier-mid"),
    ("gpt-5.6-sol", "tier-high"),
    ("tier-low", "tier-low"),
    ("tier-mid", "tier-mid"),
    ("tier-high", "tier-high"),
)

def _tier_from_model_name(model: str | None) -> str | None:
    if not model or model == "tier-auto":
        return None
    for fragment, tier in _MODEL_TO_TIER:
        if fragment in model:
            return tier
    return None

def _trace_ae_model(trace) -> str | None:
    """Resolve the ae.model value from trace tags (list of 'k:v') or metadata tags."""
    tags = getattr(trace, "tags", None) or []
    for tag in tags:
        if isinstance(tag, str) and tag.startswith("ae.model:"):
            return tag.split(":", 1)[1]
    trace_meta = getattr(trace, "metadata", None) or {}
    if isinstance(trace_meta, dict):
        meta_tags = trace_meta.get("tags")
        if isinstance(meta_tags, dict):
            return meta_tags.get("ae.model")
    return None

def _trace_tag_values(trace) -> dict[str, str]:
    """Parse a trace's Langfuse tags (list of 'k:v' strings) into a dict."""
    parsed: dict[str, str] = {}
    for tag in getattr(trace, "tags", None) or []:
        if isinstance(tag, str) and ":" in tag:
            key, value = tag.split(":", 1)
            parsed[key] = value
    return parsed

@router.get("/tier-auto-distribution", response_model=TierAutoDistributionResponse)
@cached_metric("tier-auto-distribution", TierAutoDistributionResponse)
async def get_tier_auto_distribution(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> TierAutoDistributionResponse:
    """GET /metrics/tier-auto-distribution — where tier-auto traffic landed.

    Counts ONLY requests that arrived with model="tier-auto": gateway hook 5
    (AEPQualityRouter) stamps metadata.ae_route_origin="tier-auto" BEFORE
    classification; gateway hook 6 promotes the routing breadcrumbs into trace
    TAGS (ae.route_origin / ae.routed_model / ae.router_score) because LiteLLM's
    langfuse callback reliably persists tags on the trace while request metadata
    does NOT surface on the trace root. This endpoint reads the tags first and
    falls back to trace metadata for older traces.

    Per trace:
      - quality-routed: routed model present -> bucket tier-high/mid/low,
        avg router score per tier.
      - fallback (classifier fail-open or route_mode=load|pinned opt-out):
        tier derived from the ae.model trace tag via _MODEL_TO_TIER when it
        names a concrete model, else bucketed as "fallback".

    Fetches up to 1000 traces (Langfuse scan ceiling); truncated=True when hit.
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    # Routing detail lives only in Langfuse metadata, not the facts mirror.
    # Gate on mirror presence so a cleared window returns empty, not stale data
    # (same pattern as /metrics/routing-distribution).
    if rmm.read_model_enabled() and await rmm.facts_present(project, feature, from_dt, to_dt) is False:
        return TierAutoDistributionResponse(
            project=project, feature=feature, window_from=from_ts, window_to=to_ts,
            total_tier_auto_calls=0, quality_routed_calls=0, fallback_calls=0,
            tiers=[], avg_router_score=None, truncated=False,
            note="No calls in window (read model).",
        )

    traces, truncated = await fetch_traces(client, project, feature, from_dt, to_dt)

    tier_counts: dict[str, int] = defaultdict(int)
    tier_scores: dict[str, list[float]] = defaultdict(list)
    total = 0
    quality_routed = 0

    for trace in traces:
        trace_meta = getattr(trace, "metadata", None) or {}
        if not isinstance(trace_meta, dict):
            trace_meta = {}
        tag_vals = _trace_tag_values(trace)

        origin = tag_vals.get("ae.route_origin") or trace_meta.get("ae_route_origin")
        if origin != "tier-auto":
            continue
        total += 1

        routed_model = tag_vals.get("ae.routed_model") or trace_meta.get("ae_routed_model")
        if routed_model:
            quality_routed += 1
            tier_counts[routed_model] += 1
            try:
                raw_score = tag_vals.get("ae.router_score") or trace_meta.get("ae_router_score")
                tier_scores[routed_model].append(float(raw_score))
            except (TypeError, ValueError):
                pass
        else:
            derived = _tier_from_model_name(_trace_ae_model(trace))
            tier_counts[derived or "fallback"] += 1

    all_scores = [s for scores in tier_scores.values() for s in scores]
    tier_order = {"tier-high": 0, "tier-mid": 1, "tier-low": 2, "fallback": 3}
    tiers = [
        TierAutoTierItem(
            tier=tier,
            call_count=count,
            pct_calls=100.0 * count / total if total else 0.0,
            avg_router_score=(
                sum(tier_scores[tier]) / len(tier_scores[tier]) if tier_scores[tier] else 0.0
            ),
        )
        for tier, count in sorted(
            tier_counts.items(), key=lambda kv: tier_order.get(kv[0], 99)
        )
    ]

    return TierAutoDistributionResponse(
        project=project,
        feature=feature,
        window_from=from_ts,
        window_to=to_ts,
        total_tier_auto_calls=total,
        quality_routed_calls=quality_routed,
        fallback_calls=total - quality_routed,
        tiers=tiers,
        avg_router_score=(sum(all_scores) / len(all_scores)) if all_scores else None,
        truncated=truncated,
        note=(
            "Only traffic stamped ae_route_origin=tier-auto by the gateway is "
            "counted; pre-stamp historical tier-auto calls are excluded."
        ),
    )

@router.get("/compression-stats", response_model=CompressionStatsResponse)
@cached_metric("compression-stats", CompressionStatsResponse)
async def get_compression_stats(
    project: str,
    from_ts: Annotated[str, Query(alias="from")],
    to_ts: Annotated[str, Query(alias="to")],
    feature: str | None = Query(default=None),
    client: AsyncLangfuseAPI = Depends(get_langfuse),
) -> CompressionStatsResponse:
    """Wave 2: GET /metrics/compression-stats — compression coverage and effectiveness.

    Returns compression eligibility and actual compression applied metrics,
    with cache hit rates from Redis deduplication layer.

    feature omitted = aggregate across all features for project.
    Fetches all traces (up to 1000) matching (project, [feature], window).

    Compression eligibility: % of calls with >2K tokens OR cost_per_token > threshold
    Compression coverage: % of eligible calls where compression was actually applied
    Cache hit rate: % of calls that hit the compression cache (Redis deduplication)
    """
    from_dt = _parse_ts(from_ts, "from")
    to_dt = _parse_ts(to_ts, "to")

    # Compression detail (aep_compression_*) lives only in Langfuse observation
    # output, not the bounded facts mirror. Gate on mirror presence so a cleared
    # window returns empty instead of stale Langfuse compression data.
    if rmm.read_model_enabled() and await rmm.facts_present(project, feature, from_dt, to_dt) is False:
        return await compute_compression_stats(
            traces=[], project=project, feature=feature,
            window_from=from_ts, window_to=to_ts,
        )

    # Fetch all traces for the project
    traces, truncated = await fetch_traces(client, project, feature, from_dt, to_dt)

    # Compute compression statistics from trace generation metadata
    stats_response = await compute_compression_stats(
        traces=traces,
        project=project,
        feature=feature,
        window_from=from_ts,
        window_to=to_ts,
    )

    return stats_response
