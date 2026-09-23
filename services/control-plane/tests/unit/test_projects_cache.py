"""GET /projects is on the dashboard hot path — it must be cached in-process so
repeated page loads don't each hit Azure Postgres, and the cache must invalidate
on upsert so a self-registered project appears promptly.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import routers.projects as p


def _session_returning(rows):
    result = MagicMock()
    result.scalars.return_value.all.return_value = rows
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)
    return session


@pytest.mark.asyncio
async def test_list_projects_is_cached_and_invalidated():
    p._projects_cache["expires"] = 0.0
    p._projects_cache["items"] = []
    row = SimpleNamespace(id=uuid.uuid4(), key="alpha", name="Alpha")
    session = _session_returning([row])

    r1 = await p.list_projects(session)
    r2 = await p.list_projects(session)

    assert [x.key for x in r1] == ["alpha"]
    assert [x.key for x in r2] == ["alpha"]
    # second call served from cache → DB queried exactly once
    assert session.execute.await_count == 1

    # invalidation (as the upsert path does) forces a fresh query
    p._invalidate_projects_cache()
    await p.list_projects(session)
    assert session.execute.await_count == 2
