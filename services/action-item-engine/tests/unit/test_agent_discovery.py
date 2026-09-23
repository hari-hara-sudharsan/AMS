"""Unit tests for the agent-discovery loop (ADR-0014).

Covers: fingerprint normalization/parity behavior, heuristic classification
per demo domain, environment inference ladder, LLM-response parsing +
confidence floor, tag merge semantics, untagged detection, and the job's
skip-known / persist-new orchestration with mocked Langfuse + pool.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from discovery._backfill import merge_tags
from discovery._fingerprint import (
    extract_system_prompt_from_trace,
    fingerprint_system_prompt,
    normalize_system_prompt,
)
from discovery._heuristics import (
    classify_heuristic,
    detect_domain,
    extract_agent_name,
    infer_environment,
    infer_feature,
    infer_usecase,
)
from discovery._llm_classifier import _parse_response
from discovery.job import _group_untagged, _is_untagged, run_agent_discovery, _persist, _persist_pending


# ---------------------------------------------------------------------------
# Fingerprinting
# ---------------------------------------------------------------------------
def test_normalize_strips_volatile_tokens():
    a = normalize_system_prompt(
        "You are a claims agent.  Session 123e4567-e89b-12d3-a456-426614174000 on 2026-07-17 10:30"
    )
    b = normalize_system_prompt(
        "You are a claims agent. Session 00000000-aaaa-bbbb-cccc-000000000000 on 2025-01-01 09:00"
    )
    assert a == b
    assert "<uuid>" in a and "<dt>" in a


def test_fingerprint_stable_across_whitespace_and_case():
    fp1 = fingerprint_system_prompt("You are  a FRAUD detection agent.\n\nBe careful.")
    fp2 = fingerprint_system_prompt("you are a fraud detection agent. be careful.")
    assert fp1 == fp2
    assert len(fp1) == 64


def test_extract_system_prompt_from_trace_shapes():
    msgs = [{"role": "system", "content": "You are X."}, {"role": "user", "content": "hi"}]
    assert extract_system_prompt_from_trace(SimpleNamespace(input={"messages": msgs})) == "You are X."
    assert extract_system_prompt_from_trace(SimpleNamespace(input=msgs)) == "You are X."
    assert extract_system_prompt_from_trace(SimpleNamespace(input=json.dumps({"messages": msgs}))) == "You are X."
    assert extract_system_prompt_from_trace(SimpleNamespace(input=None)) is None


# ---------------------------------------------------------------------------
# Heuristics
# ---------------------------------------------------------------------------
_HEALTHCARE_PROMPT = (
    "You are a patient triage assistant for a hospital. Review the symptoms "
    "described and classify the urgency. Follow HIPAA rules for medical data."
)
_BANKING_PROMPT = (
    "You are a fraud detection analyst for a bank. Analyze the transaction "
    "history and flag suspicious payment patterns for the compliance officer."
)


def test_detect_domain_demo_verticals():
    assert detect_domain(_HEALTHCARE_PROMPT) == "healthcare"
    assert detect_domain(_BANKING_PROMPT) == "banking"
    assert detect_domain("You answer questions about the weather.") is None


def test_extract_agent_name_patterns():
    assert extract_agent_name(_HEALTHCARE_PROMPT) == "patient-triage-assistant"
    assert extract_agent_name("Your name is ClaimsBot 9000. Help users.") == "claimsbot-9000"
    assert extract_agent_name("Role: Loan Underwriter\nAssess applications.") == "loan-underwriter"
    assert extract_agent_name("Do the thing.") is None


def test_infer_feature_and_usecase():
    assert infer_feature(_HEALTHCARE_PROMPT, "healthcare") == "patient-triage"
    assert infer_feature(_BANKING_PROMPT, "banking") == "fraud-detection"
    assert infer_usecase(_HEALTHCARE_PROMPT) == "classification"
    assert infer_usecase("Summarize the discharge note.") == "summarization"


def test_infer_environment_ladder(monkeypatch):
    # 1. Explicit URL map wins.
    monkeypatch.setenv("AEP_ENV_URL_MAP", '{"*stg.acme.com*": "staging", "10.0.0.0/8": "development"}')
    assert infer_environment("api.stg.acme.com", None) == ("staging", 0.95)
    assert infer_environment(None, "10.1.2.3") == ("development", 0.95)
    # 2. Hostname keywords.
    monkeypatch.setenv("AEP_ENV_URL_MAP", "")
    assert infer_environment("gateway.prod.acme.io", None)[0] == "production"
    assert infer_environment(None, None, key_alias="acme-dev-key")[0] == "development"
    # 3. Private IP → development; 4. default production.
    assert infer_environment(None, "192.168.1.10")[0] == "development"
    assert infer_environment(None, "52.170.10.10") == ("production", 0.4)


def test_classify_heuristic_full_resolution_with_alias():
    tags, prov = classify_heuristic(
        "ab" * 32,
        _BANKING_PROMPT,
        {"ae.key_alias": "acme-bank", "ae.client_host": "llm.prod.acme.com"},
    )
    assert tags["ae.project"] == "acme-bank"
    assert tags["ae.environment"] == "production"
    assert tags["ae.team"] == "risk"
    assert tags["ae.feature"] == "fraud-detection"
    assert tags["ae.agent_name"] == "fraud-detection-analyst"
    assert tags["ae.usecase"] == "analysis"
    assert all(p["source"] == "heuristic" for k, p in prov.items() if k.startswith("ae."))


def test_classify_heuristic_uses_prestamped_project_without_alias():
    """No key-alias capture tag, but the gateway pre-stamped a real ae.project
    (derived from the alias at request time) — the ladder must use it instead
    of fragmenting into a synthetic <domain>-<fp> project (live bug 2026-07-20)."""
    tags, prov = classify_heuristic(
        "ab" * 32,
        _BANKING_PROMPT,
        {"ae.project": "trip-concierge"},
    )
    assert tags["ae.project"] == "trip-concierge"
    assert prov["ae.project"]["confidence"] == 0.85


def test_classify_heuristic_leaves_unknowns_for_llm():
    tags, _ = classify_heuristic("cd" * 32, "Do the thing with the stuff.", {})
    # No domain, no role line → agent_name/feature/team unresolved.
    assert "ae.agent_name" not in tags
    assert "ae.feature" not in tags
    assert "ae.team" not in tags


# ---------------------------------------------------------------------------
# LLM classifier parsing
# ---------------------------------------------------------------------------
def test_parse_response_happy_and_fenced():
    raw = '{"agents": [{"index": 0, "project": "Acme Health", "team": "clinical-ops",' \
          ' "feature": "patient-intake", "usecase": "qa", "agent_name": "Intake Bot", "confidence": 0.85}]}'
    parsed = _parse_response(raw)
    assert parsed[0]["project"] == "acme-health"
    assert parsed[0]["agent_name"] == "intake-bot"
    assert parsed[0]["confidence"] == 0.85
    assert _parse_response(f"```json\n{raw}\n```")[0]["team"] == "clinical-ops"


def test_parse_response_garbage_returns_empty():
    assert _parse_response("") == {}
    assert _parse_response("not json at all") == {}
    assert _parse_response('{"agents": "nope"}') == {}


async def test_classify_batch_confidence_floor(monkeypatch):
    from discovery import _llm_classifier

    monkeypatch.setenv("AEP_AGENT_DISCOVERY_MIN_CONFIDENCE", "0.9")
    content = json.dumps({"agents": [
        {"index": 0, "project": "p", "team": "t", "feature": "f",
         "usecase": "qa", "agent_name": "a", "confidence": 0.5},
    ]})
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {"choices": [{"message": {"content": content}}]}
    client = AsyncMock()
    client.post = AsyncMock(return_value=resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    with patch.object(_llm_classifier.httpx, "AsyncClient", return_value=client):
        out = await _llm_classifier.classify_batch(
            [{"fingerprint": "f" * 64, "system_prompt": "x"}]
        )
    assert out == {}  # 0.5 < 0.9 floor


async def test_classify_batch_does_not_suppress_logging(monkeypatch):
    """The discovery classifier's gateway call must be logged (visible under
    default), not suppressed with no-log."""
    from discovery import _llm_classifier

    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {"choices": [{"message": {"content": "{}"}}]}
    client = AsyncMock()
    client.post = AsyncMock(return_value=resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    with patch.object(_llm_classifier.httpx, "AsyncClient", return_value=client):
        await _llm_classifier.classify_batch(
            [{"fingerprint": "f" * 64, "system_prompt": "x"}]
        )

    _, kwargs = client.post.call_args
    body = kwargs["json"]
    assert "no-log" not in body
    assert "ae.project:default" in body["metadata"]["tags"]


# ---------------------------------------------------------------------------
# Merge semantics + untagged detection
# ---------------------------------------------------------------------------
def test_merge_tags_existing_keys_win():
    merged = merge_tags(
        ["ae.project:sdk-project", "ae.model:tier-mid"],
        {"ae.project": "discovered", "ae.team": "risk"},
    )
    assert "ae.project:sdk-project" in merged
    assert "ae.project:discovered" not in merged
    assert "ae.team:risk" in merged


def test_merge_tags_unknown_is_not_a_writer():
    """A fallback-stamped 'k:unknown' must not block the inferred value, and
    the stale unknown entry is dropped (one value per key)."""
    merged = merge_tags(
        ["ae.project:trip-concierge", "ae.team:unknown", "ae.agent_name:unknown"],
        {"ae.team": "operations", "ae.agent_name": "fare-desk", "ae.usecase": "generation"},
    )
    assert "ae.team:operations" in merged
    assert "ae.team:unknown" not in merged
    assert "ae.agent_name:fare-desk" in merged
    assert "ae.agent_name:unknown" not in merged
    assert "ae.project:trip-concierge" in merged  # real value untouched
    assert "ae.usecase:generation" in merged


def test_merge_tags_unknown_kept_when_nothing_inferred_for_key():
    """'k:unknown' survives when the inferred set has no value for that key —
    merge never silently deletes tags it can't improve."""
    merged = merge_tags(
        ["ae.team:unknown"],
        {"ae.project": "trip-concierge"},
    )
    assert "ae.team:unknown" in merged
    assert "ae.project:trip-concierge" in merged


def test_replace_tags_forces_new_values():
    """replace_tags (rename flow): operator values win over ANY existing value."""
    from discovery._backfill import replace_tags

    replaced = replace_tags(
        ["ae.agent_name:old-name", "ae.team:risk", "other:tag"],
        {"ae.agent_name": "new-name", "ae.feature": "fraud"},
    )
    assert "ae.agent_name:new-name" in replaced
    assert "ae.agent_name:old-name" not in replaced
    assert "ae.team:risk" in replaced  # keys not renamed pass through
    assert "other:tag" in replaced
    assert "ae.feature:fraud" in replaced


def test_is_untagged_fallback_values_and_alias():
    full = {k: "v" for k in (
        "ae.project", "ae.environment", "ae.team", "ae.feature", "ae.usecase", "ae.agent_name")}
    assert not _is_untagged(full)
    assert _is_untagged({**full, "ae.team": "unknown"})
    assert _is_untagged({**full, "ae.project": "default"})
    # ae.env alias satisfies ae.environment
    aliased = dict(full)
    del aliased["ae.environment"]
    aliased["ae.env"] = "prod"
    assert not _is_untagged(aliased)


def _mk_trace(trace_id: str, tags: list, system_prompt: str):
    return SimpleNamespace(
        id=trace_id,
        tags=tags,
        input={"messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Analyze this transaction."},
        ]},
    )


def test_group_untagged_skips_fully_tagged():
    tagged = _mk_trace("t1", [
        "ae.project:p", "ae.environment:prod", "ae.team:t",
        "ae.feature:f", "ae.usecase:qa", "ae.agent_name:a",
    ], _BANKING_PROMPT)
    untagged = _mk_trace("t2", ["ae.project:default", "ae.key_alias:acme-bank"], _BANKING_PROMPT)
    groups = _group_untagged([tagged, untagged])
    assert len(groups) == 1
    (group,) = groups.values()
    assert group["traces"] == [("t2", ["ae.project:default", "ae.key_alias:acme-bank"])]
    assert group["capture"]["ae.key_alias"] == "acme-bank"


# ---------------------------------------------------------------------------
# Job orchestration
# ---------------------------------------------------------------------------
def _mock_pool(known_rows: list, backfill_rows: list | None = None):
    import asyncpg
    pool = AsyncMock(spec=asyncpg.Pool)
    conn = AsyncMock()

    async def _fetch(sql, *args):
        if "needs_backfill" in sql:
            return backfill_rows or []
        return known_rows

    conn.fetch = AsyncMock(side_effect=_fetch)
    conn.execute = AsyncMock(return_value="INSERT 0 1")
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)
    return pool, conn


def _mock_langfuse(traces: list):
    lf = MagicMock()
    result = MagicMock()
    result.data = traces
    lf.trace = MagicMock()
    lf.trace.list = AsyncMock(return_value=result)
    return lf


async def test_job_skips_known_fingerprint_but_backfills(monkeypatch):
    """A stored fingerprint is never reclassified (no LLM call), yet its
    untagged traces still get backfilled from the stored mapping."""
    fp = fingerprint_system_prompt(_BANKING_PROMPT)
    stored_tags = {
        "ae.project": "acme-bank", "ae.environment": "production", "ae.team": "risk",
        "ae.feature": "fraud-detection", "ae.usecase": "analysis", "ae.agent_name": "fraud-bot",
    }
    known_rows = [{"fingerprint": fp, "tags": json.dumps(stored_tags)}]
    pool, conn = _mock_pool(known_rows)
    langfuse = _mock_langfuse([_mk_trace("t9", [], _BANKING_PROMPT)])
    state = SimpleNamespace(langfuse=langfuse, pool=pool)

    with patch("discovery.job.classify_batch", new=AsyncMock(return_value={})) as llm, \
         patch("discovery.job.backfill_trace_tags", new=AsyncMock(return_value=1)) as bf, \
         patch("discovery.job._upsert_cp_agent", new=AsyncMock()) as cp:
        await run_agent_discovery(state)

    llm.assert_not_awaited()          # known → never recomputed
    cp.assert_not_awaited()           # known → no re-registration
    bf.assert_awaited_once()
    updates = bf.await_args.args[0]
    assert updates[0]["trace_id"] == "t9"
    assert "ae.project:acme-bank" in updates[0]["tags"]


async def test_job_persists_new_fingerprint_and_backfills(monkeypatch):
    """A new fully-heuristic fingerprint is persisted, CP-registered, backfilled."""
    pool, conn = _mock_pool([])
    trace = _mk_trace("t1", ["ae.key_alias:acme-bank", "ae.client_host:llm.prod.acme.com"], _BANKING_PROMPT)
    langfuse = _mock_langfuse([trace])
    state = SimpleNamespace(langfuse=langfuse, pool=pool)

    with patch("discovery.job.classify_batch", new=AsyncMock(return_value={})) as llm, \
         patch("discovery.job.backfill_trace_tags", new=AsyncMock(return_value=1)) as bf, \
         patch("discovery.job._upsert_cp_agent", new=AsyncMock()) as cp:
        await run_agent_discovery(state)

    llm.assert_not_awaited()  # heuristics fully resolved (alias + domain + role line)
    cp.assert_awaited_once()
    insert_calls = [c for c in conn.execute.await_args_list if "INSERT INTO discovered_agents" in c.args[0]]
    assert len(insert_calls) == 1
    assert insert_calls[0].args[2] == "acme-bank"  # project_key positional
    bf.assert_awaited_once()


async def test_job_unresolved_fingerprint_persists_pending(monkeypatch):
    """Heuristics can't resolve, LLM returns nothing → persisted as status='pending';
    no CP upsert; no backfill (unresolved traces not yet attributed).
    Renamed from test_job_unresolved_fingerprint_not_persisted."""
    pool, conn = _mock_pool([])
    trace = _mk_trace("t1", [], "Do the thing with the stuff and be quick about the stuff.")
    langfuse = _mock_langfuse([trace])
    state = SimpleNamespace(langfuse=langfuse, pool=pool)

    with patch("discovery.job.classify_batch", new=AsyncMock(return_value={})), \
         patch("discovery.job.backfill_trace_tags", new=AsyncMock(return_value=0)) as bf, \
         patch("discovery.job._upsert_cp_agent", new=AsyncMock()) as cp:
        await run_agent_discovery(state)

    insert_calls = [
        c for c in conn.execute.await_args_list
        if "INSERT INTO discovered_agents" in c.args[0]
    ]
    # Pending INSERT must exist
    assert len(insert_calls) == 1
    sql = insert_calls[0].args[0]
    assert "'pending'" in sql   # status literal in VALUES
    # No active row → no CP registration
    cp.assert_not_awaited()
    # Nothing resolved → nothing to backfill
    assert bf.await_args.args[0] == []


async def test_job_force_backfills_renamed_identity():
    """A needs_backfill row (rename via CP /discovery/review) force-replaces
    ae.* tags on matched window traces — even fully-tagged ones — and the
    flag is cleared afterwards."""
    fp = fingerprint_system_prompt(_BANKING_PROMPT)
    new_tags = {
        "ae.project": "acme-bank", "ae.environment": "production", "ae.team": "fraud-ops",
        "ae.feature": "fraud-detection", "ae.usecase": "analysis", "ae.agent_name": "fraud-sentinel",
    }
    backfill_rows = [{"fingerprint": fp, "tags": json.dumps(new_tags)}]
    # Trace already carries the OLD (auto-generated) but complete tags → not untagged.
    old_list = [f"{k}:{v}" for k, v in {**new_tags, "ae.agent_name": "old-auto-name"}.items()]
    pool, conn = _mock_pool([], backfill_rows=backfill_rows)
    langfuse = _mock_langfuse([_mk_trace("t42", old_list, _BANKING_PROMPT)])
    state = SimpleNamespace(langfuse=langfuse, pool=pool)

    with patch("discovery.job.classify_batch", new=AsyncMock(return_value={})), \
         patch("discovery.job.backfill_trace_tags", new=AsyncMock(return_value=1)) as bf, \
         patch("discovery.job._upsert_cp_agent", new=AsyncMock()):
        await run_agent_discovery(state)

    # Force pass submitted the replacement…
    force_call = bf.await_args_list[0]
    updates = force_call.args[0]
    assert updates[0]["trace_id"] == "t42"
    assert "ae.agent_name:fraud-sentinel" in updates[0]["tags"]
    assert "ae.agent_name:old-auto-name" not in updates[0]["tags"]
    # …and the flag was cleared.
    clear_calls = [
        c for c in conn.execute.await_args_list
        if "needs_backfill = false" in c.args[0]
    ]
    assert len(clear_calls) == 1


async def test_job_disabled_is_noop(monkeypatch):
    monkeypatch.setenv("AEP_AGENT_DISCOVERY_ENABLED", "false")
    langfuse = _mock_langfuse([])
    state = SimpleNamespace(langfuse=langfuse, pool=AsyncMock())
    await run_agent_discovery(state)
    langfuse.trace.list.assert_not_awaited()


async def test_job_never_raises_on_langfuse_error():
    lf = MagicMock()
    lf.trace = MagicMock()
    lf.trace.list = AsyncMock(side_effect=RuntimeError("langfuse down"))
    state = SimpleNamespace(langfuse=lf, pool=AsyncMock())
    await run_agent_discovery(state)  # must not raise (scheduler never dies)


async def test_persist_promotes_pending_row_on_conflict():
    """_persist SQL uses CASE WHEN discovered_agents.status='pending' to promote
    pending rows to active without ever overwriting an already-active row."""
    pool, conn = _mock_pool([])
    tags = {
        "ae.project": "acme-bank", "ae.environment": "production",
        "ae.team": "risk", "ae.feature": "fraud-detection",
        "ae.usecase": "analysis", "ae.agent_name": "fraud-bot",
    }
    group = {"traces": [("t1", [])], "system_prompt": "You are a fraud detection agent."}

    await _persist(pool, "f" * 64, group, tags, {}, 0.85, "heuristic")

    sql = conn.execute.await_args.args[0]
    assert "CASE WHEN" in sql
    assert "'pending'" in sql  # the condition
    assert "'active'" in sql   # the promotion target


async def test_persist_pending_inserts_with_pending_status():
    """_persist_pending writes status='pending' and NULL confidence; ON CONFLICT
    only refreshes last_seen and sample_trace_ids (never clobbers active rows)."""
    pool, conn = _mock_pool([])
    group = {"traces": [("t2", [])], "system_prompt": "Do stuff."}

    await _persist_pending(pool, "a" * 64, group, {"ae.project": "p"}, {})

    sql = conn.execute.await_args.args[0]
    assert "'pending'" in sql
    # ON CONFLICT must NOT touch tags or status (no CASE WHEN promotion here)
    assert "CASE WHEN" not in sql
    # confidence passed as None (NULL in DB)
    args = conn.execute.await_args.args
    # args: (sql, fingerprint, project_key, tags_json, environment, confidence, ...)
    assert args[5] is None  # confidence param is None
