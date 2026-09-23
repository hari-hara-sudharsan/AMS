"""Unit tests for the two-engine pool split (Workstream A).

Covers:
  * connect_args plumbing (application_name, statement_timeout, pooler cache off)
  * serving/background engine creation + env overrides
  * get_bg_session_maker fallback to serving when the bg engine can't be built
  * DATABASE_POOLER_URL routes the serving engine through the pooler; bg stays direct
  * refresh / scores sync run on the BACKGROUND engine (use_bg=True)
  * GET /metrics/refresh-status never blocks on the DB (2s best-effort)
  * @cached_metric serves stale cache on a serving-pool TimeoutError
  * GET /metrics/_pool-stats shape
"""
from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.exc import TimeoutError as SAPoolTimeoutError

import database
import domains.ingestion.router as m
import domains._shared as shared_m
from models.responses import CostPerTaskResponse

_FAKE_URL = "postgresql://u:p@db-host.internal:5432/econ"
_POOLER_URL = "postgresql://u:p@pgbouncer-host.internal:6432/econ"
_FROM, _TO = "2026-06-01T00:00:00Z", "2026-06-08T00:00:00Z"


@pytest.fixture
def reset_engines():
    """Snapshot + restore the module-level engine singletons around a test."""
    saved = (
        database._engine,
        database._async_session_maker,
        database._bg_engine,
        database._bg_session_maker,
    )
    database._engine = None
    database._async_session_maker = None
    database._bg_engine = None
    database._bg_session_maker = None
    yield
    (
        database._engine,
        database._async_session_maker,
        database._bg_engine,
        database._bg_session_maker,
    ) = saved


# ─── connect_args plumbing ────────────────────────────────────────────────────

def test_connect_args_serving_defaults():
    ca = database._build_connect_args("serving", is_pooler=False)
    ss = ca["server_settings"]
    assert ss["application_name"] == "aep-econ-serving"
    assert ss["statement_timeout"] == "15000"
    assert isinstance(ss["statement_timeout"], str)
    assert "statement_cache_size" not in ca
    assert "prepared_statement_cache_size" not in ca


def test_connect_args_background_defaults():
    ca = database._build_connect_args("background", is_pooler=False)
    ss = ca["server_settings"]
    assert ss["application_name"] == "aep-econ-bg"
    assert ss["statement_timeout"] == "120000"


def test_connect_args_env_overrides(monkeypatch):
    monkeypatch.setenv("ECONOMICS_STATEMENT_TIMEOUT_MS", "5000")
    monkeypatch.setenv("ECONOMICS_BG_STATEMENT_TIMEOUT_MS", "90000")
    assert database._build_connect_args("serving", is_pooler=False)["server_settings"][
        "statement_timeout"
    ] == "5000"
    assert database._build_connect_args("background", is_pooler=False)["server_settings"][
        "statement_timeout"
    ] == "90000"


def test_connect_args_pooler_disables_statement_cache():
    ca = database._build_connect_args("serving", is_pooler=True)
    assert ca["statement_cache_size"] == 0
    assert ca["prepared_statement_cache_size"] == 0


def test_connect_args_pooler_omits_statement_timeout():
    """Regression: transaction-mode PgBouncer rejects the ``statement_timeout``
    startup parameter with ProtocolViolationError. It MUST be absent on pooler
    connections (both roles); application_name still tags the connection."""
    for role, app in (("serving", "aep-econ-serving"), ("background", "aep-econ-bg")):
        ss = database._build_connect_args(role, is_pooler=True)["server_settings"]
        assert "statement_timeout" not in ss
        assert ss["application_name"] == app


def test_is_pooler_url_detects_pgbouncer_port():
    """The pooler is detected by port so a plain DATABASE_URL on :6432 (no
    DATABASE_POOLER_URL set) is still treated as a pooler."""
    assert database._is_pooler_url("postgresql://u:p@host:6432/db?ssl=require") is True
    assert database._is_pooler_url("postgresql://u:p@host:6432") is True
    assert database._is_pooler_url("postgresql://u:p@host:5432/db?ssl=require") is False
    assert database._is_pooler_url(None) is False


def test_is_pooler_url_honors_env_override(monkeypatch):
    monkeypatch.setenv("AEP_PGBOUNCER_PORT", "7654")
    import importlib

    importlib.reload(database)
    try:
        assert database._is_pooler_url("postgresql://u:p@host:7654/db") is True
        assert database._is_pooler_url("postgresql://u:p@host:6432/db") is False
    finally:
        monkeypatch.delenv("AEP_PGBOUNCER_PORT", raising=False)
        importlib.reload(database)


def test_create_engine_bare_pooler_url_omits_statement_timeout(reset_engines, monkeypatch):
    """Regression (prod outage): DATABASE_URL points at :6432 and no
    DATABASE_POOLER_URL is set. The serving engine must detect the pooler by port
    and build connect_args WITHOUT statement_timeout, else asyncpg raises
    ProtocolViolationError on every fresh connection (cache miss)."""
    monkeypatch.delenv("DATABASE_POOLER_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", _POOLER_URL)
    captured: dict = {}
    real = database._build_connect_args

    def _spy(role, *, is_pooler):
        captured[role] = is_pooler
        return real(role, is_pooler=is_pooler)

    monkeypatch.setattr(database, "_build_connect_args", _spy)
    eng, maker = database.create_engine()
    assert eng is not None and maker is not None
    assert captured["serving"] is True
    ss = real("serving", is_pooler=True)["server_settings"]
    assert "statement_timeout" not in ss


# ─── engine creation + env overrides ─────────────────────────────────────────

def test_create_engine_pool_defaults(reset_engines, monkeypatch):
    monkeypatch.delenv("DATABASE_POOLER_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", _FAKE_URL)
    eng, maker = database.create_engine()
    assert eng is not None and maker is not None
    assert eng.pool.size() == 3            # ECONOMICS_DB_POOL_SIZE default
    assert eng.pool._max_overflow == 2     # ECONOMICS_DB_MAX_OVERFLOW default
    assert eng.pool._timeout == 5          # ECONOMICS_DB_POOL_TIMEOUT default
    # public getter returns the serving maker
    assert database.get_session_maker() is maker


def test_create_engine_env_overrides(reset_engines, monkeypatch):
    monkeypatch.delenv("DATABASE_POOLER_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", _FAKE_URL)
    monkeypatch.setenv("ECONOMICS_DB_POOL_SIZE", "7")
    monkeypatch.setenv("ECONOMICS_DB_MAX_OVERFLOW", "4")
    monkeypatch.setenv("ECONOMICS_DB_POOL_TIMEOUT", "9")
    eng, _ = database.create_engine()
    assert eng.pool.size() == 7
    assert eng.pool._max_overflow == 4
    assert eng.pool._timeout == 9


def test_create_bg_engine_bounded(reset_engines, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", _FAKE_URL)
    eng, maker = database.create_bg_engine()
    assert eng is not None and maker is not None
    assert eng.pool.size() == 4             # ECONOMICS_BG_DB_POOL_SIZE default
    assert eng.pool._max_overflow == 1      # small headroom for a retry overlap
    assert eng.pool._timeout == 60


def test_pooler_url_routes_serving_not_background(reset_engines, monkeypatch):
    monkeypatch.setenv("DATABASE_POOLER_URL", _POOLER_URL)
    monkeypatch.setenv("DATABASE_URL", _FAKE_URL)
    serving, _ = database.create_engine()
    bg, _ = database.create_bg_engine()
    assert "6432" in str(serving.url)          # serving goes through PgBouncer
    assert "pgbouncer-host" in str(serving.url)
    assert "5432" in str(bg.url)               # bg stays direct
    assert "db-host" in str(bg.url)


# ─── bg fallback ─────────────────────────────────────────────────────────────

def test_bg_maker_falls_back_to_serving(reset_engines, monkeypatch):
    sentinel = object()
    database._async_session_maker = sentinel
    database._bg_session_maker = None
    monkeypatch.setattr(database, "create_bg_engine", lambda *a, **k: (None, None))
    assert database.get_bg_session_maker() is sentinel


def test_bg_maker_none_when_no_db(reset_engines, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_POOLER_URL", raising=False)
    assert database.get_bg_session_maker() is None


# ─── refresh / scores sync route to bg engine ────────────────────────────────

async def test_run_refresh_once_uses_bg(monkeypatch):
    import refresh
    monkeypatch.setattr(database, "create_engine", lambda *a, **k: (None, None))
    monkeypatch.setattr(database, "get_bg_session_maker", lambda: (lambda: object()))
    rws = AsyncMock(return_value={"ok": 1})
    monkeypatch.setattr(database, "run_with_session", rws)
    out = await refresh.run_refresh_once(limit=10)
    assert out == {"ok": 1}
    assert rws.await_args.kwargs.get("use_bg") is True


async def test_run_scores_sync_once_uses_bg(monkeypatch):
    import read_model
    rws = AsyncMock(return_value=3)
    monkeypatch.setattr(database, "run_with_session", rws)
    out = await read_model.run_scores_sync_once()
    assert out == 3
    assert rws.await_args.kwargs.get("use_bg") is True


async def test_run_sync_once_uses_bg_maker(monkeypatch):
    import read_model

    class _Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(database, "create_engine", lambda *a, **k: (None, None))
    called = {"bg": False}

    def _bg_maker():
        called["bg"] = True
        return lambda: _Sess()

    monkeypatch.setattr(database, "get_bg_session_maker", _bg_maker)
    monkeypatch.setattr(read_model, "sync_once", AsyncMock(return_value=5))
    out = await read_model.run_sync_once(limit=10)
    assert out == 5
    assert called["bg"] is True


# ─── refresh-status never blocks on the DB ───────────────────────────────────

async def test_refresh_status_non_blocking(monkeypatch):
    class _HangingSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, *a, **k):
            await asyncio.sleep(30)  # simulate a starved / stuck DB read

    monkeypatch.setattr(
        database, "get_session_maker", lambda: (lambda: _HangingSession())
    )
    started = time.monotonic()
    status = await m.get_refresh_status()
    elapsed = time.monotonic() - started
    assert elapsed < 2.5  # bounded by the 2s wait_for, never the 30s hang
    assert status.get("sync_state_error") == "unavailable"
    assert "is_running" in status  # in-memory status still returned


# ─── cached_metric serves stale on serving-pool timeout ──────────────────────

def _cpt_payload() -> dict:
    return {
        "project": "p",
        "feature": "all",
        "window_from": _FROM,
        "window_to": _TO,
        "cost_per_task_usd": 0.07,
        "total_cost_usd": 0.70,
        "task_count": 10,
        "truncated": False,
    }


async def test_cached_metric_serves_stale_on_pool_timeout():
    payload = _cpt_payload()

    @shared_m.cached_metric("cost-per-task", CostPerTaskResponse)
    async def handler(**kwargs):
        raise SAPoolTimeoutError("QueuePool limit of size 3 overflow 2 reached, timed out")

    # age=None → skip fresh/stale branches → synchronous compute path raises the
    # pool TimeoutError → wrapper falls back to the captured cached payload.
    with patch("domains._shared.get_cached", new=AsyncMock(return_value=(payload, None))):
        resp = await handler(project="p", feature=None, from_ts=_FROM, to_ts=_TO)

    assert isinstance(resp, CostPerTaskResponse)
    assert resp.cost_per_task_usd == 0.07


async def test_cached_metric_reraises_pool_timeout_without_cache():
    @shared_m.cached_metric("cost-per-task", CostPerTaskResponse)
    async def handler(**kwargs):
        raise SAPoolTimeoutError("timed out")

    with patch("domains._shared.get_cached", new=AsyncMock(return_value=(None, None))):
        with pytest.raises(SAPoolTimeoutError):
            await handler(project="p", feature=None, from_ts=_FROM, to_ts=_TO)


# ─── _pool-stats shape ───────────────────────────────────────────────────────

def test_pool_stats_disabled_when_no_engine(reset_engines):
    assert database.pool_stats() == {"enabled": False}


def test_pool_stats_shape_with_engines(reset_engines, monkeypatch):
    monkeypatch.delenv("DATABASE_POOLER_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", _FAKE_URL)
    database.create_engine()
    database.create_bg_engine()
    stats = database.pool_stats()
    assert stats["enabled"] is True
    for role in ("serving", "background"):
        assert set(stats[role]) == {"size", "checked_out", "overflow", "timeout"}


async def test_pool_stats_endpoint(reset_engines):
    out = await m.get_pool_stats()
    assert out == {"enabled": False}
