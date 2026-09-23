"""Unit tests for rules/_batch_signals.py and the multi-signal batch_candidate rule."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from rules._batch_signals import (
    _INTERNAL_TAGS,
    _llm_cache,
    behavioral_signal,
    combine_signals,
    extract_system_prompt,
    keyword_signal,
    llm_classify,
    prompt_signal,
)

_BATCHY_PROMPT = (
    "Summarize the following document. Process each record in the input and "
    "output JSON only. This runs as a nightly report job with no user interaction."
)
_INTERACTIVE_PROMPT = (
    "You are a support assistant. Respond to the user in a friendly "
    "conversational tone and ask clarifying questions when needed."
)


# --- extract_system_prompt ---------------------------------------------------

def test_extract_system_prompt_from_message_list():
    msgs = [{"role": "system", "content": "sys prompt"}, {"role": "user", "content": "hi"}]
    assert extract_system_prompt(msgs) == "sys prompt"
    assert extract_system_prompt(json.dumps(msgs)) == "sys prompt"
    assert extract_system_prompt({"messages": msgs}) == "sys prompt"


def test_extract_system_prompt_content_parts_and_garbage():
    msgs = [{"role": "system", "content": [{"type": "text", "text": "part a"}, {"type": "text", "text": "part b"}]}]
    assert extract_system_prompt(msgs) == "part a\npart b"
    assert extract_system_prompt("not json at all") is None
    assert extract_system_prompt(None) is None
    assert extract_system_prompt([{"role": "user", "content": "no system"}]) is None


# --- prompt_signal -----------------------------------------------------------

def test_prompt_signal_batchy_scores_high():
    score, evidence = prompt_signal(_BATCHY_PROMPT)
    assert score is not None and score > 0.5
    assert evidence["batch_markers"] >= 2


def test_prompt_signal_interactive_scores_low():
    score, evidence = prompt_signal(_INTERACTIVE_PROMPT)
    assert score is not None and score < 0.5
    assert evidence["interactive_markers"] >= 2


def test_prompt_signal_no_evidence_is_none():
    assert prompt_signal(None)[0] is None
    assert prompt_signal("")[0] is None
    assert prompt_signal("The quick brown fox jumps over the lazy dog.")[0] is None


# --- behavioral_signal -------------------------------------------------------

def _cluster_timestamps() -> list[datetime]:
    """Two tight clusters 6h apart — cron-like."""
    t0 = datetime(2026, 7, 1, 2, 0, tzinfo=timezone.utc)
    return [t0 + timedelta(seconds=i) for i in range(5)] + [
        t0 + timedelta(hours=6, seconds=i) for i in range(5)
    ]


def _steady_timestamps() -> list[datetime]:
    t0 = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    return [t0 + timedelta(minutes=10 * i) for i in range(10)]


def test_behavioral_signal_bursty_sessionless_scores_high():
    score, evidence = behavioral_signal(_cluster_timestamps(), [False] * 10)
    assert score is not None and score > 0.8
    assert evidence["sessionless_share"] == 1.0


def test_behavioral_signal_steady_with_sessions_scores_low():
    score, evidence = behavioral_signal(_steady_timestamps(), [True] * 10)
    assert score is not None and score < 0.2


def test_behavioral_signal_insufficient_data_is_none():
    score, evidence = behavioral_signal(_steady_timestamps()[:3], [False] * 3)
    assert score is None
    # non-datetime junk (e.g. MagicMock attrs) is filtered out
    assert behavioral_signal([MagicMock()] * 10, [False] * 10)[0] is None


# --- keyword_signal / combine_signals ----------------------------------------

def test_keyword_signal():
    signals = ["batch", "nightly", "report", "async"]
    assert keyword_signal("nightly_report", signals) == 1.0
    assert keyword_signal("doc-ingest", signals) == 0.0


def test_combine_signals_renormalizes_over_available():
    # keyword-only (others None) -> keyword value passes through
    assert combine_signals({"keyword": 1.0, "behavioral": None, "prompt": None}) == 1.0
    # behavioral + prompt strong, keyword 0 -> (0.25 + 0.35) / 1.0
    assert combine_signals({"keyword": 0.0, "behavioral": 1.0, "prompt": 1.0}) == 0.6
    assert combine_signals({"keyword": None, "behavioral": None, "prompt": None}) is None


# --- llm_classify ------------------------------------------------------------

def _judge_client(prob: float) -> AsyncMock:
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {
        "choices": [{"message": {"content": json.dumps(
            {"batchable_probability": prob, "reasoning": "offline pipeline"})}}]
    }
    client = AsyncMock()
    client.post = AsyncMock(return_value=resp)
    return client


async def test_llm_classify_parses_and_caches():
    _llm_cache.clear()
    client = _judge_client(0.9)
    assert await llm_classify(client, "some distinct prompt") == 0.9
    assert await llm_classify(client, "some distinct prompt") == 0.9
    assert client.post.await_count == 1  # second call served from cache
    body = client.post.await_args_list[0].kwargs["json"]
    assert body["metadata"]["tags"] == _INTERNAL_TAGS  # visible under the "default" bucket


async def test_llm_classify_fails_open():
    _llm_cache.clear()
    client = AsyncMock()
    client.post = AsyncMock(side_effect=RuntimeError("gateway down"))
    assert await llm_classify(client, "prompt") is None
    assert await llm_classify(None, "prompt") is None


# --- evaluate_batch_candidate integration -------------------------------------

def _make_trace(usecase: str, ts=None, session_id=None, extra_tags=()):
    t = MagicMock()
    t.tags = ["ae.project:proj-1", "ae.feature:ingest", f"ae.usecase:{usecase}", *extra_tags]
    t.timestamp = ts
    t.session_id = session_id
    return t


def _make_langfuse(traces, system_prompt=None):
    """Langfuse mock whose observations.get_many answers both the token-means
    fetch (fields=core,usage,model) and the io prompt fetch (fields=core,io)."""
    trace_result = MagicMock()
    trace_result.data = traces

    def make_gen_obs():
        o = MagicMock()
        o.provided_model_name = "gpt-5.6-luna"
        o.model = "gpt-5.6-luna"
        o.usage_details = {"input": 500, "output": 200}
        return o

    def make_io_obs():
        o = MagicMock()
        o.input = (
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": "go"}]
            if system_prompt else None
        )
        return o

    async def get_many(**kwargs):
        result = MagicMock()
        result.meta = MagicMock()
        result.meta.cursor = None
        result.data = [make_io_obs()] if "io" in kwargs.get("fields", "") else [make_gen_obs() for _ in range(5)]
        return result

    langfuse = AsyncMock()
    langfuse.trace = AsyncMock()
    langfuse.trace.list = AsyncMock(return_value=trace_result)
    langfuse.observations = AsyncMock()
    langfuse.observations.get_many = AsyncMock(side_effect=get_many)
    return langfuse


async def test_batch_candidate_fires_on_non_keyword_usecase_with_evidence(monkeypatch):
    """A usecase WITHOUT any batch keyword fires when behavioral + prompt
    signals corroborate (bursty, sessionless, batch-pipeline system prompt)."""
    from rules.batch_candidate import evaluate_batch_candidate

    monkeypatch.delenv("BATCH_LLM_CLASSIFIER_ENABLED", raising=False)
    traces = [
        _make_trace("doc-ingest", ts=ts, session_id=None)
        for ts in _cluster_timestamps()
    ]
    langfuse = _make_langfuse(traces, system_prompt=_BATCHY_PROMPT)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(), feature="ingest", window_hours=24, langfuse=langfuse,
    )

    assert len(result) == 1
    detection = result[0].payload["detection"]
    assert detection["signals"]["keyword"] == 0.0
    assert detection["signals"]["behavioral"] > 0.8
    assert detection["signals"]["prompt"] > 0.5
    assert detection["confidence"] >= 0.5


async def test_batch_candidate_keyword_usecase_suppressed_by_contrary_evidence(monkeypatch):
    """A keyword-matching usecase does NOT fire when the system prompt is
    interactive and the traffic is steady with sessions."""
    from rules.batch_candidate import evaluate_batch_candidate

    monkeypatch.delenv("BATCH_LLM_CLASSIFIER_ENABLED", raising=False)
    traces = [
        _make_trace("nightly_report", ts=ts, session_id=f"sess-{i}")
        for i, ts in enumerate(_steady_timestamps())
    ]
    langfuse = _make_langfuse(traces, system_prompt=_INTERACTIVE_PROMPT)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(), feature="ingest", window_hours=24, langfuse=langfuse,
    )
    assert result == []


async def test_batch_candidate_llm_judge_breaks_ambiguity(monkeypatch):
    """With the classifier enabled, an ambiguous heuristic score is settled by
    the LLM judge (batchable_probability blended in)."""
    from rules.batch_candidate import evaluate_batch_candidate

    _llm_cache.clear()
    monkeypatch.setenv("BATCH_LLM_CLASSIFIER_ENABLED", "true")
    # No usable timestamps -> behavioral None; keyword 0 + batchy prompt
    # -> heuristic (0.35*prompt)/0.75 lands in the ambiguous band.
    traces = [_make_trace("doc-ingest") for _ in range(5)]
    langfuse = _make_langfuse(traces, system_prompt=_BATCHY_PROMPT)
    judge = _judge_client(0.95)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(), feature="ingest", window_hours=24,
        langfuse=langfuse, litellm_client=judge,
    )

    assert len(result) == 1
    assert result[0].payload["detection"]["llm_judge"] == 0.95
    judge.post.assert_awaited_once()


async def test_batch_candidate_sla_veto_remains_absolute(monkeypatch):
    """Latency-sensitive SLA tag vetoes even overwhelming batch evidence."""
    from rules.batch_candidate import evaluate_batch_candidate

    monkeypatch.delenv("BATCH_LLM_CLASSIFIER_ENABLED", raising=False)
    traces = [
        _make_trace("doc-ingest", ts=ts, session_id=None,
                    extra_tags=("ae.latency_sla:realtime",))
        for ts in _cluster_timestamps()
    ]
    langfuse = _make_langfuse(traces, system_prompt=_BATCHY_PROMPT)

    result = await evaluate_batch_candidate(
        project_id=uuid.uuid4(), feature="ingest", window_hours=24, langfuse=langfuse,
    )
    assert result == []
