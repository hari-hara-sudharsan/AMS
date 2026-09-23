"""Discovery endpoints — fingerprint→tags mapping served to the gateway
stamp hook and the dashboard (ADR-0014).

Router coroutines are called directly with a mocked AsyncSession (no live
Postgres), mirroring tests/unit/test_playground.py.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

import routers.discovery as disc

_TAGS = {
    "ae.project": "acme-bank",
    "ae.environment": "production",
    "ae.team": "risk",
    "ae.feature": "fraud-detection",
    "ae.usecase": "analysis",
    "ae.agent_name": "fraud-bot",
}


def _agent_row(fingerprint="f" * 64, project_key="acme-bank", status="active"):
    return SimpleNamespace(
        fingerprint=fingerprint,
        project_key=project_key,
        tags=_TAGS,
        environment="production",
        confidence=0.8,
        tag_provenance={"ae.team": {"source": "heuristic", "confidence": 0.4}},
        source="heuristic",
        sample_trace_ids=["t1", "t2"],
        sample_system_prompt="You are a fraud detection analyst.",
        status=status,
        first_seen=datetime(2026, 7, 17, tzinfo=timezone.utc),
        last_seen=datetime(2026, 7, 17, tzinfo=timezone.utc),
    )


def _rows_session(rows, scalars=False):
    result = MagicMock()
    if scalars:
        result.scalars.return_value.all.return_value = rows
    else:
        result.all.return_value = rows
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)
    return session


async def test_list_fingerprints_compact_payload():
    row = SimpleNamespace(
        fingerprint="f" * 64, project_key="acme-bank", tags=_TAGS, confidence=0.8
    )
    session = _rows_session([row])

    entries = await disc.list_fingerprints(session, None)

    assert len(entries) == 1
    assert entries[0].fingerprint == "f" * 64
    assert entries[0].tags["ae.agent_name"] == "fraud-bot"
    # Compact contract: no samples/prompts in the gateway sync payload.
    assert set(entries[0].model_dump().keys()) == {
        "fingerprint", "project_key", "tags", "confidence"
    }


async def test_list_discovered_agents_full_shape():
    session = _rows_session([_agent_row()], scalars=True)

    items = await disc.list_discovered_agents(None, False, session)

    assert len(items) == 1
    item = items[0]
    assert item.project_key == "acme-bank"
    assert item.tag_provenance["ae.team"]["source"] == "heuristic"
    assert item.sample_trace_ids == ["t1", "t2"]
    assert item.status == "active"


async def test_list_discovered_agents_project_filter_applied():
    """RLS is INERT (v0.2) — the endpoint must add an explicit project filter."""
    session = _rows_session([], scalars=True)

    await disc.list_discovered_agents("acme-bank", False, session)

    stmt = session.execute.await_args.args[0]
    assert "project_key" in str(stmt)


# ---------------------------------------------------------------------------
# POST /discovery/register
# ---------------------------------------------------------------------------

def _register_session(existing_fps: list[str], project_id: uuid.UUID = None):
    """Build a session mock for the register endpoint.

    execute() call order:
      1. SELECT fingerprints (existing_fps check)
      2. INSERT project (ON CONFLICT DO NOTHING)
      3. SELECT project
      4. INSERT discovered_agents (per agent with prompt)
      5. INSERT agent (per agent)
      6. UPDATE agent ROI baseline (per agent)
    """
    if project_id is None:
        project_id = uuid.uuid4()
    project_row = SimpleNamespace(id=project_id, key="acme-bank", name="acme-bank")

    # Call 1: SELECT existing fingerprints
    fp_result = MagicMock()
    fp_result.all.return_value = [SimpleNamespace(fingerprint=fp) for fp in existing_fps]

    # Call 2: INSERT project ON CONFLICT DO NOTHING
    proj_insert_result = MagicMock()

    # Call 3: SELECT project
    proj_select_result = MagicMock()
    proj_select_result.scalar_one.return_value = project_row

    # Calls 4+: INSERT discovered_agents / INSERT agent — results not inspected
    generic = MagicMock()

    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[
            fp_result,
            proj_insert_result,
            proj_select_result,
            *([generic] * 12),
        ]
    )
    return session


async def test_register_happy_path_new_fingerprint():
    """One agent with system_prompt → status='registered', six tags built correctly,
    provenance source='manual', no warnings."""
    session = _register_session(existing_fps=[])

    req = disc.RegisterRequest(
        project_key="acme-bank",
        environment="production",
        team="risk",
        agents=[disc.RegisterAgent(
            name="Fraud Bot",
            system_prompt="You are a fraud detection agent for a bank.",
            feature="fraud-detection",
            usecase="analysis",
        )],
    )

    resp = await disc.register_agents(req, session, None)

    assert resp.project_key == "acme-bank"
    assert resp.warnings == []
    assert len(resp.results) == 1
    r = resp.results[0]
    assert r.status == "registered"
    assert r.fingerprint is not None and len(r.fingerprint) == 64
    assert r.tags["ae.project"] == "acme-bank"
    assert r.tags["ae.environment"] == "production"
    assert r.tags["ae.team"] == "risk"
    assert r.tags["ae.feature"] == "fraud-detection"
    assert r.tags["ae.usecase"] == "analysis"
    assert r.tags["ae.agent_name"] == "fraud-bot"
    session.commit.assert_awaited_once()


async def test_register_existing_fingerprint_returns_updated():
    """When the fingerprint already exists in discovered_agents → status='updated'."""
    prompt = "You are a fraud detection agent for a bank."
    fp = disc.fingerprint_system_prompt(prompt)
    session = _register_session(existing_fps=[fp])

    req = disc.RegisterRequest(
        project_key="acme-bank",
        agents=[disc.RegisterAgent(
            name="Fraud Bot",
            system_prompt=prompt,
            feature="fraud-detection",
        )],
    )

    resp = await disc.register_agents(req, session, None)

    assert resp.results[0].status == "updated"
    assert resp.results[0].fingerprint == fp


async def test_register_no_prompt_returns_no_prompt_with_warning():
    """Agent without system_prompt → status='no_prompt', fingerprint=None, warning."""
    # No fp SELECT needed since no fps_with_prompt; still project upsert + select
    project_row = SimpleNamespace(id=uuid.uuid4(), key="acme-bank", name="acme-bank")
    # execute() calls: project upsert, project select, agent upsert, ROI update
    proj_insert_result = MagicMock()
    proj_select_result = MagicMock()
    proj_select_result.scalar_one.return_value = project_row
    agent_result = MagicMock()

    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[proj_insert_result, proj_select_result, agent_result, MagicMock()]
    )

    req = disc.RegisterRequest(
        project_key="acme-bank",
        agents=[disc.RegisterAgent(name="Unnamed Bot")],
    )

    resp = await disc.register_agents(req, session, None)

    assert resp.results[0].status == "no_prompt"
    assert resp.results[0].fingerprint is None
    assert len(resp.warnings) == 1
    assert "no system_prompt" in resp.warnings[0]


async def test_register_updated_vs_registered_mixed():
    """Two agents: one fp already exists (updated), one new (registered)."""
    prompt_existing = "You are an existing agent."
    prompt_new = "You are a brand new agent doing new things."
    fp_existing = disc.fingerprint_system_prompt(prompt_existing)

    # fp SELECT returns only the existing fp
    fp_result = MagicMock()
    fp_result.all.return_value = [SimpleNamespace(fingerprint=fp_existing)]

    project_row = SimpleNamespace(id=uuid.uuid4(), key="acme-bank", name="acme-bank")
    proj_insert = MagicMock()
    proj_select = MagicMock()
    proj_select.scalar_one.return_value = project_row
    generic = MagicMock()

    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[fp_result, proj_insert, proj_select, *([generic] * 8)]
    )

    req = disc.RegisterRequest(
        project_key="acme-bank",
        agents=[
            disc.RegisterAgent(name="Old Bot", system_prompt=prompt_existing),
            disc.RegisterAgent(name="New Bot", system_prompt=prompt_new),
        ],
    )

    resp = await disc.register_agents(req, session, None)

    statuses = {r.name: r.status for r in resp.results}
    assert statuses["Old Bot"] == "updated"
    assert statuses["New Bot"] == "registered"


async def test_register_db_error_returns_500():
    """DB failure → rollback + HTTP 500."""
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=RuntimeError("db down"))

    req = disc.RegisterRequest(
        project_key="acme-bank",
        agents=[disc.RegisterAgent(
            name="Fraud Bot",
            system_prompt="You are a fraud detection agent.",
        )],
    )

    with pytest.raises(HTTPException) as exc:
        await disc.register_agents(req, session, None)

    assert exc.value.status_code == 500
    session.rollback.assert_awaited_once()


async def test_register_tag_defaults_applied():
    """Omitted environment/team/feature/usecase → filled with spec defaults."""
    session = _register_session(existing_fps=[])

    req = disc.RegisterRequest(
        project_key="my-project",
        agents=[disc.RegisterAgent(
            name="Simple Agent",
            system_prompt="Do things.",
        )],
    )

    resp = await disc.register_agents(req, session, None)

    r = resp.results[0]
    assert r.tags["ae.environment"] == "production"
    assert r.tags["ae.team"] == "unknown"
    assert r.tags["ae.usecase"] == "qa"
    # feature falls back to slugified name
    assert r.tags["ae.feature"] == "simple-agent"
    assert r.tags["ae.agent_name"] == "simple-agent"


# ---------------------------------------------------------------------------
# GET /discovery/pending
# ---------------------------------------------------------------------------

async def test_list_pending_agents_returns_pending_rows():
    """GET /discovery/pending returns status='pending' rows."""
    pending = _agent_row(fingerprint="a" * 64, status="pending")
    session = _rows_session([pending], scalars=True)

    items = await disc.list_pending_agents(None, session)

    assert len(items) == 1
    assert items[0].fingerprint == "a" * 64
    assert items[0].status == "pending"
    # Review gating (0023): pending items now expose status/confidence/source
    # so the UI can distinguish unresolved rows from unreviewed suggestions.
    assert set(items[0].model_dump().keys()) == {
        "fingerprint", "project_key", "tags",
        "sample_system_prompt", "sample_trace_ids",
        "first_seen", "last_seen",
        "status", "confidence", "source", "tag_provenance",
    }


async def test_list_pending_agents_project_filter():
    """RLS is INERT — pending endpoint must apply explicit project_key filter."""
    session = _rows_session([], scalars=True)

    await disc.list_pending_agents("acme-bank", session)

    stmt = session.execute.await_args.args[0]
    assert "project_key" in str(stmt)


async def test_list_pending_agents_no_filter_returns_all():
    """Without project_key param, no extra filter is applied."""
    session = _rows_session([], scalars=True)

    await disc.list_pending_agents(None, session)

    # Should have been called — no exception
    session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# POST /discovery/review (review gating, migration 0023)
# ---------------------------------------------------------------------------

def _review_session(row):
    """Session whose scalar_one_or_none returns `row` for every SELECT."""
    result = MagicMock()
    result.scalar_one_or_none.return_value = row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)
    return session


async def test_review_accept_marks_reviewed():
    row = _agent_row(status="active")
    row.reviewed = False
    row.needs_backfill = False
    session = _review_session(row)

    resp = await disc.review_agents(
        disc.ReviewRequest(items=[disc.ReviewItem(fingerprint="f" * 64, action="accept")]),
        session, None,
    )

    assert resp.results[0].status == "accepted"
    assert row.reviewed is True
    assert row.needs_backfill is False  # accept never triggers re-tagging
    session.commit.assert_awaited_once()


async def test_review_rename_overwrites_tags_and_flags_backfill():
    row = _agent_row(status="active")
    row.tags = dict(_TAGS)
    row.reviewed = False
    row.needs_backfill = False
    session = _review_session(row)

    resp = await disc.review_agents(
        disc.ReviewRequest(items=[disc.ReviewItem(
            fingerprint="f" * 64,
            action="rename",
            tags={"ae.agent_name": "Fraud Sentinel", "ae.team": "Fraud Ops"},
        )]),
        session, None,
    )

    r = resp.results[0]
    assert r.status == "renamed"
    assert row.tags["ae.agent_name"] == "fraud-sentinel"  # slugified
    assert row.tags["ae.team"] == "fraud-ops"
    assert row.tags["ae.project"] == "acme-bank"  # untouched keys preserved
    assert row.reviewed is True
    assert row.needs_backfill is True
    assert row.source == "manual"
    assert row.confidence == 1.0
    assert row.tag_provenance["ae.agent_name"] == {"source": "manual", "confidence": 1.0}


async def test_review_rename_without_tags_is_invalid():
    row = _agent_row(status="active")
    session = _review_session(row)

    resp = await disc.review_agents(
        disc.ReviewRequest(items=[disc.ReviewItem(fingerprint="f" * 64, action="rename")]),
        session, None,
    )

    assert resp.results[0].status == "invalid"


async def test_review_accept_on_pending_row_is_invalid():
    """A pending (unresolved) row has nothing usable to accept."""
    row = _agent_row(status="pending")
    session = _review_session(row)

    resp = await disc.review_agents(
        disc.ReviewRequest(items=[disc.ReviewItem(fingerprint="f" * 64, action="accept")]),
        session, None,
    )

    assert resp.results[0].status == "invalid"


async def test_review_unknown_fingerprint_not_found():
    session = _review_session(None)

    resp = await disc.review_agents(
        disc.ReviewRequest(items=[disc.ReviewItem(fingerprint="x" * 64, action="accept")]),
        session, None,
    )

    assert resp.results[0].status == "not_found"


# ---------------------------------------------------------------------------
# PARITY CONTRACT test — fingerprint module must match gateway/AIE vectors
# ---------------------------------------------------------------------------

def test_fingerprint_parity_contract():
    """CP fingerprint.py must produce the same normalization as the gateway hook
    and AIE job (services/gateway/tests/test_discovery_stamp.py parity vector)."""
    from fingerprint import fingerprint_system_prompt as cp_fp
    from fingerprint import normalize_system_prompt as cp_norm

    raw = "You ARE   a Fraud\nagent. Session 123e4567-e89b-12d3-a456-426614174000 on 2026-07-17"
    expected_norm = "you are a fraud agent. session <uuid> on <dt>"
    expected_hex = hashlib.sha256(expected_norm.encode("utf-8")).hexdigest()

    assert cp_norm(raw) == expected_norm
    assert cp_fp(raw) == expected_hex


def test_fingerprint_slugify_helper():
    """_slugify normalizes non-alphanumeric chars and trims dashes."""
    assert disc._slugify("Fraud Bot!") == "fraud-bot"
    assert disc._slugify("  spaces  ") == "spaces"
    assert disc._slugify("multiple---dashes") == "multiple-dashes"
    assert disc._slugify("") == ""
