"""Unit tests for compression statistics computation (OPT-03 Wave 2).

Tests compression metrics extraction from traces, ratio calculation,
and per-feature breakdown.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from routers.compute_compression import compute_compression_stats


class TestCompressionStatsComputation:
    """Test compression metrics computation."""

    def test_compression_stats_empty_traces(self):
        """Empty trace list returns zero metrics."""
        metrics = compute_compression_stats([])
        assert metrics["total_calls"] == 0
        assert metrics["eligible_calls"] == 0
        assert metrics["compressed_calls"] == 0
        assert metrics["avg_compression_ratio"] == 0.0
        assert metrics["total_tokens_saved"] == 0

    def test_compression_stats_no_compression(self):
        """Traces without compression metadata return zero compression metrics."""
        # Mock traces without compression metadata
        traces = [
            MagicMock(
                id="trace-1",
                output={"generation": {}},
                input={},
            ),
            MagicMock(
                id="trace-2",
                output={"generation": {}},
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert metrics["total_calls"] == 2
        assert metrics["eligible_calls"] == 0
        assert metrics["compressed_calls"] == 0

    def test_compression_stats_single_compressed_call(self):
        """Single compressed call metrics are correct."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": False,
                    }
                },
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert metrics["total_calls"] == 1
        assert metrics["eligible_calls"] == 1
        assert metrics["compressed_calls"] == 1
        assert metrics["avg_compression_ratio"] == 0.5
        assert metrics["total_tokens_saved"] == 50

    def test_compression_stats_multiple_calls(self):
        """Multiple calls average correctly."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": False,
                    }
                },
                input={},
            ),
            MagicMock(
                id="trace-2",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.4,
                        "aep_compression_tokens_saved": 60,
                        "aep_compression_cache_hit": True,
                    }
                },
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert metrics["total_calls"] == 2
        assert metrics["eligible_calls"] == 2
        assert metrics["compressed_calls"] == 2
        # Average ratio: (0.5 + 0.4) / 2 = 0.45
        assert abs(metrics["avg_compression_ratio"] - 0.45) < 0.01
        # Total tokens saved: 50 + 60 = 110
        assert metrics["total_tokens_saved"] == 110

    def test_compression_stats_cache_hit_rate(self):
        """Cache hit rate calculation is correct."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": True,
                    }
                },
                input={},
            ),
            MagicMock(
                id="trace-2",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.4,
                        "aep_compression_tokens_saved": 60,
                        "aep_compression_cache_hit": False,
                    }
                },
                input={},
            ),
            MagicMock(
                id="trace-3",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": True,
                    }
                },
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        # Cache hit rate: 2 hits / 3 total = 66.67%
        assert abs(metrics["cache_hit_rate"] - 66.67) < 1.0

    def test_compression_stats_eligibility_pct(self):
        """Eligibility percentage calculation."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                    }
                },
                input={},
            ),
            MagicMock(
                id="trace-2",
                output={"generation": {}},
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        # Eligibility: 1 compressed / 2 total = 50%
        assert abs(metrics["eligibility_pct"] - 50.0) < 1.0

    def test_compression_stats_per_feature(self):
        """Per-feature breakdown is computed."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": False,
                    }
                },
                input={"ae": {"feature": "search"}},
            ),
            MagicMock(
                id="trace-2",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.4,
                        "aep_compression_tokens_saved": 60,
                        "aep_compression_cache_hit": True,
                    }
                },
                input={"ae": {"feature": "search"}},
            ),
            MagicMock(
                id="trace-3",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.3,
                        "aep_compression_tokens_saved": 70,
                        "aep_compression_cache_hit": True,
                    }
                },
                input={"ae": {"feature": "summarize"}},
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert "search" in metrics["by_feature"]
        assert "summarize" in metrics["by_feature"]

        # search feature: 2 calls
        search_stats = metrics["by_feature"]["search"]
        assert search_stats["call_count"] == 2
        assert search_stats["tokens_saved_total"] == 110  # 50 + 60

        # summarize feature: 1 call
        summarize_stats = metrics["by_feature"]["summarize"]
        assert summarize_stats["call_count"] == 1
        assert summarize_stats["tokens_saved_total"] == 70

    def test_compression_stats_missing_input(self):
        """Traces with missing input default to 'unknown' feature."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                    }
                },
                input=None,
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert "unknown" in metrics["by_feature"]

    def test_compression_stats_zero_cache_hits(self):
        """Cache hit rate is 0% when no cache hits."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": False,
                    }
                },
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert metrics["cache_hit_rate"] == 0.0

    def test_compression_stats_all_cache_hits(self):
        """Cache hit rate is 100% when all calls hit."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        "aep_compression_cache_hit": True,
                    }
                },
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        assert metrics["cache_hit_rate"] == 100.0

    def test_compression_stats_missing_cache_hit_field(self):
        """Missing aep_compression_cache_hit field treated as miss."""
        traces = [
            MagicMock(
                id="trace-1",
                output={
                    "generation": {
                        "aep_compression_ratio": 0.5,
                        "aep_compression_tokens_saved": 50,
                        # Missing aep_compression_cache_hit
                    }
                },
                input={},
            ),
        ]
        metrics = compute_compression_stats(traces)
        # Missing field defaults to False (cache miss)
        assert metrics["cache_hit_rate"] == 0.0
