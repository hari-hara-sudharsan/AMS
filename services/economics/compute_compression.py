"""Compression metrics computation for Phase 08 Wave 2."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from models.responses import CompressionStatsItem, CompressionStatsResponse


async def compute_compression_stats(
    traces: list,
    project: str,
    feature: Optional[str],
    window_from: str,
    window_to: str,
    truncated: bool = False,
) -> CompressionStatsResponse:
    """Compute compression statistics from Langfuse traces.

    Extracts aep_compression_* metadata from trace generation output,
    aggregates by feature, and returns CompressionStatsResponse.
    """
    total_calls = len(traces)

    eligible_calls = 0
    compressed_calls = 0
    total_tokens_saved = 0
    total_cache_hits = 0
    total_cache_total = 0
    all_ratios: list[float] = []

    # System prompt compression counters
    sys_total_tokens_saved = 0
    sys_cache_hits = 0
    sys_cache_total = 0
    sys_ratios: list[float] = []

    by_feature: dict[str, dict] = defaultdict(lambda: {
        "call_count": 0,
        "ratios": [],
        "tokens_saved": 0,
        "latencies_ms": [],
        "cache_hits": 0,
        "cache_total": 0,
        "sys_ratios": [],
        "sys_tokens_saved": 0,
        "sys_cache_hits": 0,
        "sys_cache_total": 0,
    })

    for trace in traces:
        feat = _extract_feature(trace)
        gen_output = {}
        if trace.output and isinstance(trace.output, dict):
            gen_output = trace.output.get("generation") or {}

        # User prompt compression metrics
        has_user_compression = "aep_compression_ratio" in gen_output
        if has_user_compression:
            eligible_calls += 1
            compressed_calls += 1

            ratio = float(gen_output.get("aep_compression_ratio", 0.5))
            tokens_saved = int(gen_output.get("aep_compression_tokens_saved", 0))
            cache_hit = bool(gen_output.get("aep_compression_cache_hit", False))
            latency_ms = float(gen_output.get("aep_compression_latency_ms", 0.0))

            all_ratios.append(ratio)
            total_tokens_saved += tokens_saved
            total_cache_total += 1
            if cache_hit:
                total_cache_hits += 1

            by_feature[feat]["call_count"] += 1
            by_feature[feat]["ratios"].append(ratio)
            by_feature[feat]["tokens_saved"] += tokens_saved
            by_feature[feat]["latencies_ms"].append(latency_ms)
            by_feature[feat]["cache_total"] += 1
            if cache_hit:
                by_feature[feat]["cache_hits"] += 1

        # System prompt compression metrics (tracked separately)
        has_sys_compression = "aep_sys_compression_ratio" in gen_output
        if has_sys_compression:
            sys_ratio = float(gen_output.get("aep_sys_compression_ratio", 0.5))
            sys_tokens = int(gen_output.get("aep_sys_compression_tokens_saved", 0))
            sys_hit = bool(gen_output.get("aep_sys_compression_cache_hit", False))

            sys_ratios.append(sys_ratio)
            sys_total_tokens_saved += sys_tokens
            sys_cache_total += 1
            if sys_hit:
                sys_cache_hits += 1

            by_feature[feat]["sys_ratios"].append(sys_ratio)
            by_feature[feat]["sys_tokens_saved"] += sys_tokens
            by_feature[feat]["sys_cache_total"] += 1
            if sys_hit:
                by_feature[feat]["sys_cache_hits"] += 1

    avg_ratio_overall = sum(all_ratios) / len(all_ratios) if all_ratios else 0.0
    eligibility_pct = (eligible_calls / total_calls * 100) if total_calls > 0 else 0.0
    coverage_pct = (compressed_calls / eligible_calls * 100) if eligible_calls > 0 else 0.0
    cache_hit_rate_overall = (
        total_cache_hits / total_cache_total * 100
        if total_cache_total > 0
        else 0.0
    )

    avg_sys_ratio = sum(sys_ratios) / len(sys_ratios) if sys_ratios else 0.0
    sys_cache_hit_rate = (
        sys_cache_hits / sys_cache_total * 100 if sys_cache_total > 0 else 0.0
    )

    stats_items: list[CompressionStatsItem] = []
    for feat_name, s in sorted(by_feature.items()):
        feat_ratio = sum(s["ratios"]) / len(s["ratios"]) if s["ratios"] else 0.0
        feat_latency = sum(s["latencies_ms"]) / len(s["latencies_ms"]) if s["latencies_ms"] else 0.0
        feat_cache = (s["cache_hits"] / s["cache_total"] * 100) if s["cache_total"] > 0 else 0.0
        feat_sys_ratio = sum(s["sys_ratios"]) / len(s["sys_ratios"]) if s["sys_ratios"] else 0.0
        feat_sys_cache = (
            s["sys_cache_hits"] / s["sys_cache_total"] * 100
            if s["sys_cache_total"] > 0
            else 0.0
        )
        stats_items.append(
            CompressionStatsItem(
                feature=feat_name,
                call_count=s["call_count"],
                avg_compression_ratio=round(feat_ratio, 4),
                tokens_saved_total=s["tokens_saved"],
                avg_latency_ms=round(feat_latency, 2),
                cache_hit_rate=round(feat_cache, 1),
                avg_sys_compression_ratio=round(feat_sys_ratio, 4),
                sys_tokens_saved_total=s["sys_tokens_saved"],
                sys_cache_hit_rate=round(feat_sys_cache, 1),
            )
        )

    return CompressionStatsResponse(
        project=project,
        window_from=window_from,
        window_to=window_to,
        compression_stats=stats_items,
        total_calls=total_calls,
        eligible_calls=eligible_calls,
        compressed_calls=compressed_calls,
        eligibility_pct=round(eligibility_pct, 1),
        compression_coverage_pct=round(coverage_pct, 1),
        avg_compression_ratio_overall=round(avg_ratio_overall, 4),
        total_tokens_saved=total_tokens_saved,
        cache_hit_rate_overall=round(cache_hit_rate_overall, 1),
        avg_sys_compression_ratio=round(avg_sys_ratio, 4),
        sys_tokens_saved_total=sys_total_tokens_saved,
        sys_cache_hit_rate_overall=round(sys_cache_hit_rate, 1),
        truncated=truncated,
        note="Wave 2: Compression stats from LLMLingua-2 hook metadata.",
    )


def _extract_feature(trace) -> str:
    tags = getattr(trace, "tags", None) or []
    for tag in tags:
        if isinstance(tag, str) and tag.startswith("ae.feature:"):
            return tag[len("ae.feature:"):]
    return "untagged"
