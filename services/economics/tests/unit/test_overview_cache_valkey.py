"""Unit tests for the shared Valkey/Redis L2 overview cache (p4-valkey-cache).

No live redis is required: the async client is mocked with AsyncMock and
injected via ``overview_cache.set_client``. These tests assert the L2 layer is
strictly non-breaking — when disabled or erroring, behaviour is EXACTLY the
in-process-only (L1) cache.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

import overview_cache
import read_model
import ingest_checkpoint


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

_PROJECT = "proj-a"
_WINDOW = "7d"
_COMPUTED_AT = datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
_WATERMARK = datetime(2024, 1, 2, 3, 0, 0, tzinfo=timezone.utc)


def _payload() -> dict:
    # cost_per_task.window_from/window_to must match the (from_dt, to_dt) every
    # test calls get_or_compute_overview with (_COMPUTED_AT for both) -- read_model's
    # _bounds_match() gates all three cache layers (L1, L2, PG snapshot row) on this,
    # rejecting a stale moving-window snapshot. Without it every test here silently
    # falls through to a full recompute via compute_overview_from_rollups instead of
    # exercising the cache-layer behaviour these tests are actually about.
    return {
        "total_cost_usd": 1.23,
        "task_count": 7,
        "freshness": {},
        "cost_per_task": {
            "window_from": _COMPUTED_AT.isoformat(),
            "window_to": _COMPUTED_AT.isoformat(),
        },
    }


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    """Isolate each test: clear L1, reset the L2 singleton, drop env URLs."""
    read_model._overview_cache.clear()
    # These tests exercise the cache layering, not the ingestion checkpoint; make
    # the (new) cutoff read a no-op so it neither queries the mocked session nor
    # gates snapshots.
    monkeypatch.setattr(ingest_checkpoint, "get_ingest_cutoff", AsyncMock(return_value=None))
    for var in (
        "REDIS_URL",
        "VALKEY_URL",
        "REDIS_HOST",
        "VALKEY_HOST",
        "ECONOMICS_VALKEY_ENABLED",
    ):
        monkeypatch.delenv(var, raising=False)
    overview_cache.reset_client()
    yield
    overview_cache.reset_client()
    read_model._overview_cache.clear()


class _RaisingSession:
    """AsyncSession stand-in whose execute() fails the test if ever called."""

    async def execute(self, *args, **kwargs):
        raise AssertionError("Postgres query executed — Valkey did not short-circuit")


# ---------------------------------------------------------------------------
# 1. Disabled by default -> no-ops, in-process-only behaviour
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_disabled_when_no_url(monkeypatch):
    """No URL / no client -> enabled() False and all ops are no-ops."""
    assert overview_cache.enabled() is False
    assert await overview_cache.get(_PROJECT, _WINDOW) is None
    # set/invalidate must not raise even with nothing configured.
    await overview_cache.set(_PROJECT, _WINDOW, _payload(), _COMPUTED_AT, _WATERMARK)
    await overview_cache.invalidate(_PROJECT, _WINDOW)


@pytest.mark.asyncio
async def test_disabled_read_path_hits_postgres(monkeypatch):
    """With L2 disabled, get_or_compute_overview loads from PG exactly as today."""
    assert overview_cache.enabled() is False

    row = (_payload(), _COMPUTED_AT, _WATERMARK, 0.0)
    result = AsyncMock()
    result.fetchone = lambda: row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)

    out = await read_model.get_or_compute_overview(
        session, _PROJECT, _WINDOW, _COMPUTED_AT, _COMPUTED_AT
    )
    assert out["total_cost_usd"] == 1.23
    session.execute.assert_awaited_once()
    # L1 was seeded.
    assert (_PROJECT, _WINDOW) in read_model._overview_cache


# ---------------------------------------------------------------------------
# 2. Read-through: L1 miss + Valkey hit -> seeds L1, PG NOT queried
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_read_through_valkey_hit_short_circuits_pg(monkeypatch):
    envelope = json.dumps(
        {
            "payload": _payload(),
            "computed_at": _COMPUTED_AT.isoformat(),
            "source_watermark": _WATERMARK.isoformat(),
        }
    )
    client = AsyncMock()
    client.get = AsyncMock(return_value=envelope)
    overview_cache.set_client(client)
    assert overview_cache.enabled() is True

    session = _RaisingSession()  # execute() would raise if reached
    out = await read_model.get_or_compute_overview(
        session, _PROJECT, _WINDOW, _COMPUTED_AT, _COMPUTED_AT
    )

    assert out["total_cost_usd"] == 1.23
    client.get.assert_awaited_once()
    # L1 seeded from the L2 hit.
    cached = read_model._overview_cache[(_PROJECT, _WINDOW)]
    assert cached[1] == _COMPUTED_AT
    assert cached[2] == _WATERMARK


# ---------------------------------------------------------------------------
# 3. Write-through: PG-load path writes envelope with jittered TTL
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_write_through_on_pg_load(monkeypatch):
    client = AsyncMock()
    client.get = AsyncMock(return_value=None)   # L2 miss -> fall through to PG
    client.set = AsyncMock()
    overview_cache.set_client(client)

    row = (_payload(), _COMPUTED_AT, _WATERMARK, 0.0)
    result = AsyncMock()
    result.fetchone = lambda: row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)

    out = await read_model.get_or_compute_overview(
        session, _PROJECT, _WINDOW, _COMPUTED_AT, _COMPUTED_AT
    )
    assert out["total_cost_usd"] == 1.23

    client.set.assert_awaited_once()
    args, kwargs = client.set.call_args
    key = args[0]
    body = args[1]
    assert key == f"aep:overview:{_PROJECT}:{_WINDOW}"

    envelope = json.loads(body)
    assert envelope["payload"]["total_cost_usd"] == 1.23
    assert envelope["computed_at"] == _COMPUTED_AT.isoformat()
    assert envelope["source_watermark"] == _WATERMARK.isoformat()

    ttl = kwargs["ex"]
    lo = overview_cache.OVERVIEW_CACHE_TTL_SECONDS
    hi = lo + overview_cache.TTL_JITTER_SECONDS
    assert lo <= ttl <= hi


# ---------------------------------------------------------------------------
# 4. Invalidate: recompute-style call issues a DEL for the key
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_invalidate_issues_del(monkeypatch):
    client = AsyncMock()
    client.delete = AsyncMock()
    overview_cache.set_client(client)

    await overview_cache.invalidate(_PROJECT, _WINDOW)

    client.delete.assert_awaited_once_with(f"aep:overview:{_PROJECT}:{_WINDOW}")


@pytest.mark.asyncio
async def test_recompute_snapshot_awaits_invalidate(monkeypatch):
    """recompute_snapshot must DEL the shared key after persisting."""
    client = AsyncMock()
    client.delete = AsyncMock()
    overview_cache.set_client(client)

    async def fake_compute(session, project_key, window_label, from_dt, to_dt):
        return {"freshness": {"source_watermark": _WATERMARK.isoformat()}}

    monkeypatch.setattr(read_model, "_compute_overview", fake_compute)

    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()

    await read_model.recompute_snapshot(
        session, _PROJECT, _WINDOW, _COMPUTED_AT, _COMPUTED_AT
    )

    client.delete.assert_awaited_with(f"aep:overview:{_PROJECT}:{_WINDOW}")


# ---------------------------------------------------------------------------
# 5. Graceful fallback: redis get/set raising -> no exception propagates
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_error_degrades_to_none(monkeypatch):
    client = AsyncMock()
    client.get = AsyncMock(side_effect=RuntimeError("valkey down"))
    overview_cache.set_client(client)

    # Direct API degrades to None.
    assert await overview_cache.get(_PROJECT, _WINDOW) is None


@pytest.mark.asyncio
async def test_read_path_survives_valkey_get_error(monkeypatch):
    """A raising L2 get must not break the read; PG load still succeeds."""
    client = AsyncMock()
    client.get = AsyncMock(side_effect=RuntimeError("valkey down"))
    client.set = AsyncMock(side_effect=RuntimeError("valkey down"))
    overview_cache.set_client(client)

    row = (_payload(), _COMPUTED_AT, _WATERMARK, 0.0)
    result = AsyncMock()
    result.fetchone = lambda: row
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)

    out = await read_model.get_or_compute_overview(
        session, _PROJECT, _WINDOW, _COMPUTED_AT, _COMPUTED_AT
    )
    # Read still returns correct payload despite both L2 ops raising.
    assert out["total_cost_usd"] == 1.23
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_set_error_is_silent(monkeypatch):
    client = AsyncMock()
    client.set = AsyncMock(side_effect=RuntimeError("valkey down"))
    overview_cache.set_client(client)
    # Must not raise.
    await overview_cache.set(_PROJECT, _WINDOW, _payload(), _COMPUTED_AT, _WATERMARK)


@pytest.mark.asyncio
async def test_l1_still_serves_first(monkeypatch):
    """A warm L1 entry must short-circuit before L2 is consulted."""
    client = AsyncMock()
    client.get = AsyncMock(side_effect=AssertionError("L2 consulted despite warm L1"))
    overview_cache.set_client(client)

    read_model._overview_cache[(_PROJECT, _WINDOW)] = (
        time.monotonic() + read_model.OVERVIEW_CACHE_TTL_SECONDS,
        _COMPUTED_AT,
        _WATERMARK,
        _payload(),
    )

    session = _RaisingSession()
    out = await read_model.get_or_compute_overview(
        session, _PROJECT, _WINDOW, _COMPUTED_AT, _COMPUTED_AT
    )
    assert out["total_cost_usd"] == 1.23
    client.get.assert_not_awaited()
