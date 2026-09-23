"""Unit tests for the Langfuse scores mirror + attribution columns (p2-langfuse-sync).

Covers:
- normalize_spend_row extracting usecase/user_segment from ae.* metadata.
- sync_scores_once mapping scores -> langfuse_scores rows (project_key resolution
  via the trace->facts join with 'default' fallback, PII-safe string_value, and
  the MAX-watermark update).
- fetch_langfuse_scores pagination + from_timestamp passthrough.

All DB access is mocked with unittest.mock (no real Postgres/Langfuse).
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import read_model
import ingest_checkpoint


UTC = timezone.utc


@pytest.fixture(autouse=True)
def _reset_ingest_cutoff_cache():
    """The ingestion-cutoff read is TTL-cached at module scope; reset it around
    each test so the fake-session's checkpoint result never leaks across tests."""
    ingest_checkpoint._invalidate_cache()
    yield
    ingest_checkpoint._invalidate_cache()


# --------------------------------------------------------------------------- #
# 1. normalize_spend_row attribution extraction
# --------------------------------------------------------------------------- #
def test_normalize_spend_row_extracts_usecase_and_user_segment():
    row = {
        "request_id": "r-1",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.01",
        "prompt_tokens": 5,
        "completion_tokens": 7,
        "total_tokens": 12,
        "metadata": {
            "ae.project": "alpha",
            "ae.usecase": "support-bot",
            "ae.user_segment": "enterprise",
        },
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.usecase == "support-bot"
    assert fact.user_segment == "enterprise"
    assert fact.project_key == "alpha"


def test_normalize_spend_row_usecase_segment_none_when_absent():
    row = {
        "request_id": "r-2",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.02",
        "metadata": {"ae.project": "beta"},
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.usecase is None
    assert fact.user_segment is None


def test_normalize_spend_row_remaps_playground_marker_in_metadata_to_default():
    """Playground/sandbox runs carry the reserved ae.playground marker. They must
    never land under a real project, but their spend is real cost, so they are
    remapped into the shared "default" bucket instead of dropped."""
    row = {
        "request_id": "pg-1",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.05",
        "prompt_tokens": 10,
        "completion_tokens": 20,
        "metadata": {"ae.project": "claims-processing", "ae.playground": "1"},
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "default"


def test_normalize_spend_row_remaps_playground_marker_in_request_tags_list_to_default():
    """The marker also arrives via the LiteLLM request_tags LIST of key:value
    strings (uploaded agents with a custom ae.project are still remapped, never
    left under the customer-supplied project)."""
    row = {
        "request_id": "pg-2",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.07",
        "request_tags": [
            "ae.project:some-customer-project",
            "ae.environment:prod",
            "ae.playground:1",
        ],
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "default"


def test_normalize_spend_row_remaps_legacy_context_optimizer_to_platform():
    """Legacy AIE calls must not be charged to the inspected project."""
    row = {
        "request_id": "aie-context-1",
        "startTime": datetime(2026, 8, 25, 8, 21, tzinfo=UTC),
        "spend": "0.001",
        "metadata": {
            "ae.project": "plant-operations",
            "ae.team": "claims-processing",
            "ae.environment": "production",
            "ae.agent_name": "aep-context-optimizer",
            "ae.operation": "context-suggestion",
        },
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "default"
    assert fact.team == "aep-platform"
    assert fact.environment == "system"
    assert fact.agent_name == "aep-context-optimizer"
    assert fact.metadata["ae.project"] == "plant-operations"


def test_normalize_spend_row_keeps_similarly_named_customer_agent():
    """Agent name alone must not reclassify normal customer traffic."""
    row = {
        "request_id": "customer-context-1",
        "startTime": datetime(2026, 8, 25, 8, 21, tzinfo=UTC),
        "spend": "0.001",
        "metadata": {
            "ae.project": "plant-operations",
            "ae.agent_name": "aep-context-optimizer",
            "ae.operation": "customer-analysis",
        },
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "plant-operations"


def test_normalize_spend_row_aliases_claims_intake_to_insurance_claims():
    """The active insurance workload belongs to the registered legacy project."""
    row = {
        "request_id": "claims-intake-1",
        "startTime": datetime(2026, 8, 25, 8, 21, tzinfo=UTC),
        "spend": "0.01",
        "metadata": {"ae.project": "claims-intake", "ae.agent_name": "intake-specialist"},
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "insurance-claims"
    assert fact.metadata["ae.project"] == "claims-intake"


def test_normalize_spend_row_keeps_normal_traffic_without_marker():
    """Sanity: a normal row without the marker is still ingested."""
    row = {
        "request_id": "ok-1",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.03",
        "request_tags": ["ae.project:real-project", "ae.environment:prod"],
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "real-project"


def test_normalize_spend_row_skips_denylisted_project_key():
    """Historical playground rows predate the ae.playground marker. They must be
    dropped by project-key denylist so a full re-sync never re-ingests them.
    Covers known sandbox/demo keys (uploaded workflows + internal demos), plus
    claims-processing (the dashboard's reserved PLAYGROUND_PROJECT_KEY).
    NOTE: "default" is intentionally NOT denylisted — see
    test_normalize_spend_row_keeps_default_visible below."""
    for pk in ("bfs-loan-origination", "abi", "travel-planning", "claims-processing"):
        row = {
            "request_id": f"hist-pg-{pk}",
            "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
            "spend": "0.09",
            "prompt_tokens": 12,
            "completion_tokens": 8,
            # No ae.playground marker (predates it) — only the project key.
            "metadata": {"ae.project": pk},
        }
        assert pk in read_model.EXCLUDED_PROJECT_KEYS
        assert read_model.normalize_spend_row(row) is None, pk


def test_normalize_spend_row_keeps_insurance_claims_project():
    """The real insurance-claims workload must remain visible to economics."""
    row = {
        "request_id": "insurance-claims-1",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.09",
        "metadata": {"ae.project": "insurance-claims"},
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "insurance-claims"


def test_normalize_spend_row_keeps_default_visible():
    """"default" must NEVER be denylisted — it is the shared bucket for
    genuinely-untagged spend AND internal AEP system-agent traffic (LLMLingua
    compressor, eval-judge, discovery/batch/router classifiers, playground),
    so that spend stays visible in cost/optimization views."""
    assert "default" not in read_model.EXCLUDED_PROJECT_KEYS
    row = {
        "request_id": "def-1",
        "startTime": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        "spend": "0.04",
        "prompt_tokens": 5,
        "completion_tokens": 6,
        "metadata": {"ae.project": "default", "ae.agent_name": "llmlingua-compressor"},
    }
    fact = read_model.normalize_spend_row(row)
    assert fact is not None
    assert fact.project_key == "default"
    assert fact.agent_name == "llmlingua-compressor"


# --------------------------------------------------------------------------- #
# Fake async session helpers for sync_scores_once
# --------------------------------------------------------------------------- #
def _make_session(trace_rows, project_rows, wm_row=None):
    """Build a mocked AsyncSession whose execute() dispatches on the SQL text.

    Records every (sql, params) call in session.calls for later assertions.
    """
    session = MagicMock()
    session.calls = []

    def _execute(clause, params=None):
        sql = str(clause)
        session.calls.append((sql, params))
        res = MagicMock()
        if "metrics_sync_state" in sql and sql.strip().upper().startswith("SELECT"):
            res.fetchone.return_value = wm_row
        elif "FROM llm_call_facts" in sql:
            res.mappings.return_value.all.return_value = trace_rows
        elif "FROM projects" in sql:
            res.fetchall.return_value = project_rows
        elif "ingestion_checkpoint" in sql:
            # No ingestion cutoff set in these tests -> get_ingest_cutoff() => None.
            res.first.return_value = None
        return res

    session.execute = AsyncMock(side_effect=_execute)
    session.commit = AsyncMock()
    return session


@pytest.mark.asyncio
async def test_sync_scores_once_maps_rows_and_resolves_project_keys():
    scores = [
        {
            "source_score_id": "s1",
            "trace_id": "t1",
            "observation_id": "o1",
            "name": "outcome",
            "value": 0.9,
            "string_value": None,
            "data_type": "NUMERIC",
            "timestamp": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        },
        {
            "source_score_id": "s2",
            "trace_id": "t2",  # unknown trace -> 'default' fallback
            "observation_id": None,
            "name": "toxicity",
            "value": None,
            "string_value": "pass",
            "data_type": "CATEGORICAL",
            "timestamp": datetime(2026, 6, 2, 10, 0, tzinfo=UTC),  # MAX
        },
    ]
    # t1 -> alpha; t2 not returned -> falls back to 'default'
    trace_rows = [{"source_request_id": "t1", "project_key": "alpha"}]
    project_rows = [("uuid-alpha", "alpha")]  # 'default' has no id -> None

    session = _make_session(trace_rows, project_rows)
    client = MagicMock()

    with patch.object(read_model.fetchers, "fetch_langfuse_scores",
                      new=AsyncMock(return_value=scores)):
        count = await read_model.sync_scores_once(session, client=client)

    assert count == 2

    # Locate the upsert INSERT into langfuse_scores and grab its executemany rows.
    upsert = [c for c in session.calls if "INSERT INTO langfuse_scores" in c[0]]
    assert len(upsert) == 1
    rows = upsert[0][1]
    assert isinstance(rows, list) and len(rows) == 2
    by_id = {r["source_score_id"]: r for r in rows}

    # NUMERIC row: value kept, project_key resolved via trace map. The lean mirror
    # schema no longer carries string_value/observation_id/data_type.
    assert by_id["s1"]["value"] == 0.9
    assert by_id["s1"]["project_key"] == "alpha"
    assert by_id["s1"]["project_id"] == "uuid-alpha"
    assert "string_value" not in by_id["s1"]
    assert "observation_id" not in by_id["s1"]
    assert "data_type" not in by_id["s1"]

    # CATEGORICAL row: value None, 'default' fallback; no string_value in lean schema.
    assert "string_value" not in by_id["s2"]
    assert by_id["s2"]["value"] is None
    assert by_id["s2"]["project_key"] == "default"
    assert by_id["s2"]["project_id"] is None

    # PII: no comment/rationale key anywhere.
    for r in rows:
        for banned in ("comment", "rationale", "message", "input", "output"):
            assert banned not in r


@pytest.mark.asyncio
async def test_sync_scores_once_watermark_uses_max_timestamp_and_id():
    scores = [
        {
            "source_score_id": "s-early",
            "trace_id": "t1",
            "observation_id": None,
            "name": "outcome",
            "value": 0.5,
            "string_value": None,
            "data_type": "NUMERIC",
            "timestamp": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        },
        {
            "source_score_id": "s-late",
            "trace_id": "t1",
            "observation_id": None,
            "name": "outcome",
            "value": 0.8,
            "string_value": None,
            "data_type": "NUMERIC",
            "timestamp": datetime(2026, 6, 5, 12, 0, tzinfo=UTC),  # MAX
        },
    ]
    trace_rows = [{"source_request_id": "t1", "project_key": "alpha"}]
    project_rows = [("uuid-alpha", "alpha")]
    session = _make_session(trace_rows, project_rows)

    with patch.object(read_model.fetchers, "fetch_langfuse_scores",
                      new=AsyncMock(return_value=scores)):
        await read_model.sync_scores_once(session, client=MagicMock())

    wm_call = [c for c in session.calls if "INSERT INTO metrics_sync_state" in c[0]]
    assert len(wm_call) == 1
    params = wm_call[0][1]
    assert params["source"] == read_model.SCORES_SOURCE
    assert params["last_seen_start_time"] == datetime(2026, 6, 5, 12, 0, tzinfo=UTC)
    assert params["last_seen_request_id"] == "s-late"
    session.commit.assert_awaited()


# --------------------------------------------------------------------------- #
# 3. mirror_retention wiring (eviction gate + N1 retention floor)
#    NOTE: batching/eviction correctness lives in test_mirror_retention.py; here
#    we only assert the WIRING into sync_scores_once.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_sync_scores_once_no_eviction_when_disabled(monkeypatch):
    """Eviction gate OFF (env unset) => evict_once is never awaited and no floor
    is applied (current behavior preserved)."""
    import mirror_retention

    monkeypatch.delenv("ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED", raising=False)
    spy = AsyncMock(return_value={"enabled": False, "deleted": 0})
    monkeypatch.setattr(mirror_retention, "evict_once", spy)

    scores = [
        {
            "source_score_id": "s-old",
            "trace_id": "t1",
            "name": "outcome",
            "value": 0.5,
            "timestamp": datetime(2020, 1, 1, 0, 0, tzinfo=UTC),  # very old
        },
        {
            "source_score_id": "s-new",
            "trace_id": "t1",
            "name": "outcome",
            "value": 0.9,
            "timestamp": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        },
    ]
    trace_rows = [{"source_request_id": "t1", "project_key": "alpha"}]
    project_rows = [("uuid-alpha", "alpha")]
    session = _make_session(trace_rows, project_rows)

    with patch.object(read_model.fetchers, "fetch_langfuse_scores",
                      new=AsyncMock(return_value=scores)):
        count = await read_model.sync_scores_once(session, client=MagicMock())

    # No floor when disabled: both rows ingested.
    assert count == 2
    upsert = [c for c in session.calls if "INSERT INTO langfuse_scores" in c[0]]
    ids = {r["source_score_id"] for r in upsert[0][1]}
    assert ids == {"s-old", "s-new"}
    spy.assert_not_awaited()


@pytest.mark.asyncio
async def test_sync_scores_once_evicts_and_applies_floor_when_enabled(monkeypatch):
    """Eviction gate ON => evict_once awaited exactly once, and the N1 retention
    floor drops scores older than the retention window before the upsert."""
    import mirror_retention

    monkeypatch.setenv("ECONOMICS_SCORES_MIRROR_EVICTION_ENABLED", "true")
    spy = AsyncMock(return_value={"enabled": True, "deleted": 3, "batches": 1})
    monkeypatch.setattr(mirror_retention, "evict_once", spy)

    scores = [
        {
            "source_score_id": "s-old",
            "trace_id": "t1",
            "name": "outcome",
            "value": 0.5,
            "timestamp": datetime(2020, 1, 1, 0, 0, tzinfo=UTC),  # older than retention
        },
        {
            "source_score_id": "s-new",
            "trace_id": "t1",
            "name": "outcome",
            "value": 0.9,
            "timestamp": datetime(2026, 6, 1, 10, 0, tzinfo=UTC),  # within window
        },
    ]
    trace_rows = [{"source_request_id": "t1", "project_key": "alpha"}]
    project_rows = [("uuid-alpha", "alpha")]
    session = _make_session(trace_rows, project_rows)

    with patch.object(read_model.fetchers, "fetch_langfuse_scores",
                      new=AsyncMock(return_value=scores)):
        count = await read_model.sync_scores_once(session, client=MagicMock())

    # N1 floor drops the very-old score; only the recent one is upserted.
    assert count == 1
    upsert = [c for c in session.calls if "INSERT INTO langfuse_scores" in c[0]]
    ids = {r["source_score_id"] for r in upsert[0][1]}
    assert ids == {"s-new"}

    # N2 eviction ran exactly once, on the same session.
    spy.assert_awaited_once()
    assert spy.await_args.args[0] is session


@pytest.mark.asyncio
async def test_sync_scores_once_returns_zero_without_client():
    session = _make_session([], [])
    with patch.object(read_model.fetchers, "fetch_langfuse_scores",
                      new=AsyncMock(return_value=[])):
        with patch.object(read_model, "_build_langfuse_client", return_value=None):
            count = await read_model.sync_scores_once(session, client=None)
    assert count == 0


# --------------------------------------------------------------------------- #
# 4. fetch_langfuse_scores pagination
# --------------------------------------------------------------------------- #
def _score_obj(sid, trace, name, value, data_type, ts, string_value=None, obs=None):
    s = MagicMock()
    s.id = sid
    s.trace_id = trace
    s.observation_id = obs
    s.name = name
    s.value = value
    s.data_type = data_type
    s.timestamp = ts
    s.string_value = string_value
    return s


@pytest.mark.asyncio
async def test_fetch_langfuse_scores_paginates_and_passes_from_timestamp():
    from fetchers import fetch_langfuse_scores

    page1 = MagicMock(
        data=[_score_obj("s1", "t1", "outcome", 0.9, "NUMERIC",
                         datetime(2026, 6, 1, tzinfo=UTC))],
        meta=MagicMock(total_pages=2),
    )
    page2 = MagicMock(
        data=[_score_obj("s2", "t2", "toxicity", None, "CATEGORICAL",
                         datetime(2026, 6, 2, tzinfo=UTC), string_value="pass")],
        meta=MagicMock(total_pages=2),
    )

    client = MagicMock()
    client.scores = MagicMock()
    client.scores.get_many = AsyncMock(side_effect=[page1, page2])

    from_ts = datetime(2026, 6, 1, tzinfo=UTC)
    to_ts = datetime(2026, 6, 3, tzinfo=UTC)
    result = await fetch_langfuse_scores(client, from_ts, to_ts)

    assert len(result) == 2
    assert client.scores.get_many.await_count == 2
    # from_timestamp forwarded on the first page call.
    first_kwargs = client.scores.get_many.await_args_list[0].kwargs
    assert first_kwargs["from_timestamp"] == from_ts
    assert first_kwargs["data_type"] == "NUMERIC"

    by_id = {r["source_score_id"]: r for r in result}
    assert by_id["s1"]["value"] == 0.9
    assert by_id["s1"]["string_value"] is None  # NUMERIC -> no string_value
    assert by_id["s2"]["string_value"] == "pass"  # CATEGORICAL -> kept
    assert by_id["s2"]["value"] is None
    # PII: never expose a comment/rationale field.
    for r in result:
        assert "comment" not in r
        assert "rationale" not in r
