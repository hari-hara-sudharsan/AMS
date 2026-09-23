"""WS4 tests: Postgres advisory lock enforces a single active scheduler.

The lock now lives on a DEDICATED direct ``asyncpg.connect`` connection (NOT a
pool slot), so ``acquire_scheduler_lock`` mocks ``scheduler.asyncpg.connect``.

acquire_scheduler_lock(pool) returns (lock_conn, should_register):
  * lock granted     → (conn, True)  → jobs registered
  * lock denied      → (None, False) → jobs NOT registered
  * pool is None     → (None, True)  → jobs registered (DB down / single-instance)
  * connect fails    → (None, True)  → degrade-open (pool exists, lock connect failed)
  * lock query error → (None, True)  → degrade-open
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from scheduler import acquire_scheduler_lock, scheduler_advisory_lock_key

_DSN = "******localhost:5432/aep"


def test_advisory_lock_key_is_stable():
    # blake2b('aep_aie_scheduler', 8) → signed int. Documented constant.
    assert scheduler_advisory_lock_key() == 1738393669635122074


@pytest.mark.asyncio
async def test_lock_acquired_registers_jobs(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", _DSN)
    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=True)
    pool = AsyncMock()  # truthy — only a DB-liveness signal now

    with patch("scheduler.asyncpg.connect", new=AsyncMock(return_value=conn)) as connect:
        lock_conn, should_register = await acquire_scheduler_lock(pool)

    assert should_register is True
    assert lock_conn is conn
    connect.assert_awaited_once()
    conn.fetchval.assert_awaited_once()
    conn.close.assert_not_awaited()  # held for process lifetime


@pytest.mark.asyncio
async def test_lock_denied_skips_registration(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", _DSN)
    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=False)
    pool = AsyncMock()

    with patch("scheduler.asyncpg.connect", new=AsyncMock(return_value=conn)):
        lock_conn, should_register = await acquire_scheduler_lock(pool)

    assert should_register is False
    assert lock_conn is None
    conn.close.assert_awaited_once()  # dedicated connection closed, not returned to a pool


@pytest.mark.asyncio
async def test_pool_none_registers_degraded():
    # No pool means the DB was unreachable at boot — degrade-open without a doomed connect.
    with patch("scheduler.asyncpg.connect", new=AsyncMock()) as connect:
        lock_conn, should_register = await acquire_scheduler_lock(None)

    assert should_register is True
    assert lock_conn is None
    connect.assert_not_awaited()


@pytest.mark.asyncio
async def test_lock_query_error_registers_degraded(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", _DSN)
    conn = AsyncMock()
    conn.fetchval = AsyncMock(side_effect=RuntimeError("advisory lock unavailable"))
    pool = AsyncMock()

    with patch("scheduler.asyncpg.connect", new=AsyncMock(return_value=conn)):
        lock_conn, should_register = await acquire_scheduler_lock(pool)

    # A transient query error must not disable the scheduler entirely.
    assert should_register is True
    assert lock_conn is None
    conn.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_connect_failure_registers_degraded(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", _DSN)
    pool = AsyncMock()

    # Dedicated lock connect fails but the pool exists → degrade-open (register jobs).
    with patch("scheduler.asyncpg.connect", new=AsyncMock(side_effect=OSError("no route to host"))):
        lock_conn, should_register = await acquire_scheduler_lock(pool)

    assert should_register is True
    assert lock_conn is None
