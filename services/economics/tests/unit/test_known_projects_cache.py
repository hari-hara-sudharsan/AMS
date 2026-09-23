"""Overview hot-path optimization: /metrics/known-projects must be cached
in-process so repeated dashboard loads don't each hit Azure Postgres.
"""
from __future__ import annotations

import pytest

import domains.ingestion.router as m


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeSession:
    def __init__(self, counter):
        self._counter = counter

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, *a, **k):
        self._counter["n"] += 1
        return _FakeResult([("p1", 5), ("p2", 3)])


@pytest.mark.asyncio
async def test_known_projects_is_cached(monkeypatch):
    # reset module cache
    m._known_projects_cache["expires"] = 0.0
    m._known_projects_cache["projects"] = []
    counter = {"n": 0}
    monkeypatch.setattr(m.database, "get_session_maker", lambda: (lambda: _FakeSession(counter)))

    r1 = await m.get_known_projects()
    r2 = await m.get_known_projects()

    assert r1["projects"] == ["p1", "p2"]
    assert r2["projects"] == ["p1", "p2"]
    # Second call served from cache → DB executed exactly once.
    assert counter["n"] == 1
