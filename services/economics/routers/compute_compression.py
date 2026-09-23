"""Compression metrics computation (OPT-03 Wave 2).

Computes compression statistics from trace data:
  - Compression coverage: % of calls eligible and actually compressed
  - Compression ratio: average compressed/original token ratio
  - Token savings: total tokens saved across all calls
  - Cache hit rate: % of calls that hit Redis cache

Extracts from Langfuse trace metadata:
  - aep_compression_ratio: float (0.0-1.0)
  - aep_compression_tokens_saved: int
  - aep_compression_original_tokens: int
  - aep_compression_cache_hit: bool (optional)
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

import numpy as np


def compute_compression_stats(traces: list) -> dict:
    """Compute compression statistics from traces.

    Args:
        traces: List of Langfuse trace objects with generation metadata

    Returns:
        Dictionary with compression metrics:
        {
            "total_calls": int,
            "eligible_calls": int,
            "compressed_calls": int,
            "eligibility_pct": float,
            "coverage_pct": float,
            "avg_compression_ratio": float,
            "total_tokens_saved": int,
            "cache_hit_rate": float,
            "by_feature": {
                "feature_name": {
                    "call_count": int,
                    "avg_compression_ratio": float,
                    "tokens_saved_total": int,
                    "cache_hit_rate": float,
                }
            }
        }
    """
    total_calls = len(traces)
    if total_calls == 0:
        return {
            "total_calls": 0,
            "eligible_calls": 0,
            "compressed_calls": 0,
            "eligibility_pct": 0.0,
            "coverage_pct": 0.0,
            "avg_compression_ratio": 0.0,
            "total_tokens_saved": 0,
            "cache_hit_rate": 0.0,
            "by_feature": {},
        }

    eligible_calls = 0
    compressed_calls = 0
    total_tokens_saved = 0
    cache_hits = 0
    cache_misses = 0
    compression_ratios = []

    by_feature = defaultdict(lambda: {
        "call_count": 0,
        "ratios": [],
        "tokens_saved": 0,
        "cache_hits": 0,
        "cache_misses": 0,
    })

    for trace in traces:
        feature = _extract_feature(trace)
        gen_output = trace.output.get("generation", {}) if trace.output else {}

        # Check if compression was applied
        has_compression_ratio = "aep_compression_ratio" in gen_output
        if has_compression_ratio:
            eligible_calls += 1
            compressed_calls += 1

            ratio = gen_output.get("aep_compression_ratio", 0.5)
            tokens_saved = gen_output.get("aep_compression_tokens_saved", 0)
            cache_hit = gen_output.get("aep_compression_cache_hit", False)

            compression_ratios.append(ratio)
            total_tokens_saved += tokens_saved

            if cache_hit:
                cache_hits += 1
            else:
                cache_misses += 1

            by_feature[feature]["call_count"] += 1
            by_feature[feature]["ratios"].append(ratio)
            by_feature[feature]["tokens_saved"] += tokens_saved
            if cache_hit:
                by_feature[feature]["cache_hits"] += 1
            else:
                by_feature[feature]["cache_misses"] += 1

    # Compute aggregates
    avg_compression_ratio = (
        np.mean(compression_ratios) if compression_ratios else 0.0
    )
    eligibility_pct = (eligible_calls / total_calls * 100) if total_calls > 0 else 0.0
    coverage_pct = (
        (compressed_calls / eligible_calls * 100) if eligible_calls > 0 else 0.0
    )
    cache_hit_rate = (
        (cache_hits / (cache_hits + cache_misses) * 100)
        if (cache_hits + cache_misses) > 0
        else 0.0
    )

    # Compute per-feature stats
    by_feature_result = {}
    for feature, stats in by_feature.items():
        feature_hit_rate = (
            (stats["cache_hits"] / (stats["cache_hits"] + stats["cache_misses"]) * 100)
            if (stats["cache_hits"] + stats["cache_misses"]) > 0
            else 0.0
        )
        by_feature_result[feature] = {
            "call_count": stats["call_count"],
            "avg_compression_ratio": (
                np.mean(stats["ratios"]) if stats["ratios"] else 0.0
            ),
            "tokens_saved_total": stats["tokens_saved"],
            "cache_hit_rate": feature_hit_rate,
        }

    return {
        "total_calls": total_calls,
        "eligible_calls": eligible_calls,
        "compressed_calls": compressed_calls,
        "eligibility_pct": eligibility_pct,
        "coverage_pct": coverage_pct,
        "avg_compression_ratio": avg_compression_ratio,
        "total_tokens_saved": total_tokens_saved,
        "cache_hit_rate": cache_hit_rate,
        "by_feature": by_feature_result,
    }


def _extract_feature(trace) -> str:
    """Extract feature name from trace metadata.

    Returns "unknown" if feature tag is not present.
    """
    if not trace or not hasattr(trace, "input"):
        return "unknown"

    if isinstance(trace.input, dict):
        return trace.input.get("ae", {}).get("feature", "unknown")

    return "unknown"
