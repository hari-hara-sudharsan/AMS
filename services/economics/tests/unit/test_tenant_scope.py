"""Unit tests for the RLS per-transaction scoping helper (see migration 0011).

``apply_project_scope`` sets the ``app.project_key`` GUC via a parameterized
``set_config(..., true)`` call so the value is transaction-local (PgBouncer-safe)
and injection-safe. These tests assert it issues exactly that statement with the
expected bound parameters, including the empty-string normalization for
empty/None project keys.
"""
from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from database import apply_project_scope


def _extract_call(session):
    """Return (sql_text, params) from the single recorded execute() call."""
    assert session.execute.await_count == 1
    args, kwargs = session.execute.await_args
    stmt = args[0]
    params = args[1] if len(args) > 1 else kwargs.get("parameters") or kwargs.get("params")
    return str(stmt.text), params


async def test_apply_project_scope_sets_guc():
    session = AsyncMock()
    await apply_project_scope(session, "acme")

    sql_text, params = _extract_call(session)
    assert "set_config" in sql_text
    assert "app.project_key" in sql_text
    assert params == {"pk": "acme"}


@pytest.mark.parametrize("project_key", ["", None])
async def test_apply_project_scope_empty_or_none_normalizes_to_empty(project_key):
    session = AsyncMock()
    await apply_project_scope(session, project_key)

    sql_text, params = _extract_call(session)
    assert "set_config" in sql_text
    assert "app.project_key" in sql_text
    assert params == {"pk": ""}
