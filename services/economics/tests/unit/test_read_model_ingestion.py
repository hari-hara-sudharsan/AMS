"""Unit tests for read_model.normalize_spend_row ingestion denylist behavior."""
from __future__ import annotations

import read_model as rm


def test_normalize_spend_row_keeps_aep_internal():
    """aep-internal must survive ingestion - it's a real, visible project now,
    not a denylisted sandbox key."""
    row = {
        "request_id": "req-1",
        "id": "req-1",
        "startTime": "2026-08-01T00:00:00",
        "metadata": {"ae.project": "aep-internal"},
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
        "spend": "0.01",
        "endTime": "2026-08-01T00:00:01",
    }
    fact = rm.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "aep-internal"
