"""Playground workflow CRUD — durable Postgres storage that replaces the
dashboard's old browser-localStorage persistence.

These call the router coroutines directly with a mocked AsyncSession (no live
Postgres), mirroring tests/unit/test_projects_cache.py.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

import routers.playground as pw


def _row(storage_id="wf", project="demo", doc=None, saved_at=None):
    return SimpleNamespace(
        storage_id=storage_id,
        project=project,
        doc=doc or {"id": storage_id, "project": project, "agents": []},
        saved_at=saved_at or datetime(2026, 7, 9, tzinfo=timezone.utc),
    )


def _scalars_all_session(rows):
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)
    return session


def test_slugify_normalizes_and_falls_back():
    assert pw._slugify("BFS Loan Origination!") == "bfs-loan-origination"
    assert pw._slugify("   ") == "custom-workflow"


async def test_list_workflows_maps_rows_to_camelcase_items():
    session = _scalars_all_session([_row("alpha"), _row("beta")])

    items = await pw.list_workflows(session)

    assert [i.storageId for i in items] == ["alpha", "beta"]
    assert items[0].savedAt.startswith("2026-07-09")
    assert items[0].doc["id"] == "alpha"


async def test_unique_storage_id_suffixes_on_collision():
    session = _scalars_all_session(["intake", "intake-2"])
    assert await pw._unique_storage_id(session, "intake") == "intake-3"


async def test_unique_storage_id_returns_base_when_free():
    session = _scalars_all_session([])
    assert await pw._unique_storage_id(session, "intake") == "intake"


async def test_save_workflow_upsert_with_explicit_storage_id():
    saved = _row("keep-me", project="edited")
    result = MagicMock()
    result.scalar_one.return_value = saved
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)

    req = pw.WorkflowSaveRequest(project="edited", doc={"id": "keep-me"}, storageId="keep-me")
    item = await pw.save_workflow(req, session)

    assert item.storageId == "keep-me"
    session.commit.assert_awaited_once()


async def test_save_workflow_generates_unique_id_when_absent():
    # First execute() → uniqueness probe (no rows); second → upsert returning row.
    probe = MagicMock()
    probe.scalars.return_value.all.return_value = []
    upsert = MagicMock()
    upsert.scalar_one.return_value = _row("vehicle-diagnostic")
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[probe, upsert])

    req = pw.WorkflowSaveRequest(project="Vehicle diagnostic", doc={"id": "vehicle-diagnostic"})
    item = await pw.save_workflow(req, session)

    assert item.storageId == "vehicle-diagnostic"
    session.commit.assert_awaited_once()


async def test_save_workflow_rejects_empty_doc():
    session = AsyncMock()
    with pytest.raises(HTTPException) as exc:
        await pw.save_workflow(pw.WorkflowSaveRequest(project="x", doc={}), session)
    assert exc.value.status_code == 422


async def test_delete_workflow_commits():
    session = AsyncMock()
    session.execute = AsyncMock()
    await pw.delete_workflow("gone", session)
    session.execute.assert_awaited_once()
    session.commit.assert_awaited_once()
