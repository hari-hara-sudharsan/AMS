"""SQLAlchemy async engines and session factories for the Economics Service.

Two-engine split (pool isolation)
---------------------------------
This service serves the dashboard hot path (fast, latency-sensitive reads) AND
runs long background jobs (the ~60s sync/refresh cycle, tail-risk refresh, scores
mirror sync). Both talk to a SHARED, small PostgreSQL server (~50 connection slots)
that is also used by cloud replicas and LiteLLM. A single pool let a 60s refresh
cycle (a Semaphore-bounded fan-out of snapshot recomputes, each holding a session)
consume every slot, starving `/metrics/*` reads for 30-90s and occasionally 500ing
with "remaining connection slots are reserved for roles with the SUPERUSER
attribute".

To isolate the two workloads we run TWO independent engines / pools:

* ``serving``    — the default, used by every API request path. Small, tight
                   timeouts so a request fails fast (and falls back to serve-stale)
                   instead of hanging. ``ECONOMICS_DB_POOL_SIZE`` (3) +
                   ``ECONOMICS_DB_MAX_OVERFLOW`` (2), ``ECONOMICS_DB_POOL_TIMEOUT``
                   (5s), ``statement_timeout`` ``ECONOMICS_STATEMENT_TIMEOUT_MS``
                   (15000ms).
* ``background`` — used by the long-running jobs (refresh, tail-risk, scores sync,
                   sync_metrics). A bounded pool that can never grow into the
                   serving budget: ``ECONOMICS_BG_DB_POOL_SIZE`` (4), max_overflow
                   1, pool_timeout 60s, ``statement_timeout``
                   ``ECONOMICS_BG_STATEMENT_TIMEOUT_MS`` (120000ms). (Was 2/0 —
                   too tight: refresh_all holds one session for its own
                   sync/rollup work for the whole cycle, the snapshot fan-out
                   needs at least one more even at concurrency=1, and a retry
                   can briefly need a second before the first is released.)

A 60s sync now checks out at most 5 background connections and can NEVER exhaust
the serving slots.

Public API is unchanged: ``get_session_maker()`` (and ``create_engine()``) return
the SERVING maker so all existing call-sites keep working. Background jobs opt in
via ``get_bg_session_maker()`` (which falls back to the serving maker when a
background engine cannot be created).

Connection identification & guardrails
--------------------------------------
Each engine tags its asyncpg connections with an ``application_name``
(``aep-econ-serving`` / ``aep-econ-bg``, visible in ``pg_stat_activity``) and a
server-side ``statement_timeout`` so a runaway query cannot pin a slot forever.
asyncpg ``server_settings`` values MUST be strings.

Pooler support (PgBouncer)
--------------------------
If ``DATABASE_POOLER_URL`` is set, the SERVING engine connects through it
(PgBouncer transaction pooling, conventionally :6432). Transaction-mode pooling breaks
server-side prepared statements, so the serving engine then disables both asyncpg's
statement cache (``statement_cache_size=0``) and SQLAlchemy's asyncpg
prepared-statement cache (``prepared_statement_cache_size=0``). The BACKGROUND
engine ALWAYS uses the direct ``DATABASE_URL`` (long jobs benefit from prepared
statements and don't need the pooler).

Passthrough mode
----------------
If no URL is available the engine is not created and the service continues in
cache-disabled passthrough mode (no crash) — the pattern the tests rely on.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Awaitable, Callable, TypeVar

logger = logging.getLogger(__name__)

# Module-level singletons.
# ``_engine`` / ``_async_session_maker`` are the SERVING engine + maker (kept under
# these names so the historic public API and internal helpers are unchanged).
_engine = None
_async_session_maker = None
# Background engine + maker (lazily created on first get_bg_session_maker()).
_bg_engine = None
_bg_session_maker = None

T = TypeVar("T")

# Transient connection failures worth retrying. Fresh TLS handshakes to a
# remote PostgreSQL through a corporate proxy take 3-6s; a single slow
# handshake can trip the OS socket semaphore window -> OSError WinError 121, or a
# plain ConnectionError / asyncpg connect timeout. These are NOT logic errors, so
# the sync/refresh path retries instead of returning HTTP 500.
_TRANSIENT_DB_MARKERS = (
    "semaphore timeout",          # WinError 121
    "winerror 121",
    "connection was forcibly",    # WinError 10054
    "connection reset",
    "timeout expired",
    "could not connect",
    "connection refused",
    "server closed the connection",
    "ssl",
)


def is_transient_db_error(exc: BaseException) -> bool:
    """Return True when exc looks like a transient connect/handshake failure."""
    if isinstance(exc, (OSError, ConnectionError, asyncio.TimeoutError)):
        return True
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _TRANSIENT_DB_MARKERS)


def _coerce_asyncpg_url(url: str) -> str:
    """Coerce a sync driver scheme to asyncpg — SQLAlchemy's async engine
    otherwise defaults to psycopg2 (not installed) for a bare postgresql://."""
    if url.startswith("postgresql+psycopg2://"):
        return "postgresql+asyncpg://" + url[len("postgresql+psycopg2://"):]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://"):]
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://"):]
    return url


# Managed PostgreSQL offerings conventionally expose a built-in PgBouncer on port
# 6432 (the direct PostgreSQL port is 5432). Transaction-mode PgBouncer REJECTS unknown
# startup parameters (e.g. ``statement_timeout``) with
# ``ProtocolViolationError: unsupported startup parameter``. We therefore need to
# know whether a given URL targets the pooler even when it was supplied via plain
# ``DATABASE_URL`` (not ``DATABASE_POOLER_URL``), so the connect args can drop the
# incompatible startup param. Override the detected port with
# ``AEP_PGBOUNCER_PORT`` if a deployment uses a non-default pooler port.
_PGBOUNCER_PORT = os.environ.get("AEP_PGBOUNCER_PORT", "6432")


def _is_pooler_url(url: str | None) -> bool:
    """True when the URL points at a PgBouncer transaction pooler (by port).

    Detected so ``statement_timeout`` (and other server-side startup params) are
    NOT sent on the startup packet — transaction-mode PgBouncer rejects them.
    """
    if not url:
        return False
    return f":{_PGBOUNCER_PORT}/" in url or url.endswith(f":{_PGBOUNCER_PORT}")


def _build_connect_args(role: str, *, is_pooler: bool) -> dict[str, Any]:
    """asyncpg connect_args for the given engine role.

    ``server_settings`` tags each connection with an application_name and (on
    DIRECT connections only) a server-side statement_timeout (both MUST be
    strings for asyncpg). Through PgBouncer transaction pooling the
    ``statement_timeout`` startup parameter is UNSUPPORTED and raises
    ``ProtocolViolationError`` on connect, so it is omitted for pooler URLs; the
    tight SQLAlchemy ``pool_timeout`` (serving) still bounds a hung checkout.
    Pooler connections also disable prepared-statement caching (asyncpg +
    SQLAlchemy dialect) so pooled connections don't trip on server-side prepared
    statements.
    """
    connect_timeout = float(os.environ.get("ECONOMICS_DB_CONNECT_TIMEOUT", "30"))
    if role == "background":
        app_name = "aep-econ-bg"
        stmt_ms = os.environ.get("ECONOMICS_BG_STATEMENT_TIMEOUT_MS", "120000")
    else:
        app_name = "aep-econ-serving"
        stmt_ms = os.environ.get("ECONOMICS_STATEMENT_TIMEOUT_MS", "15000")

    server_settings: dict[str, str] = {"application_name": app_name}
    if not is_pooler and stmt_ms:
        # DIRECT connection only: a server-side statement_timeout is safe here.
        # asyncpg requires server_settings values to be strings.
        server_settings["statement_timeout"] = str(stmt_ms)

    connect_args: dict[str, Any] = {
        "timeout": connect_timeout,
        "server_settings": server_settings,
    }
    if is_pooler:
        # Transaction-mode PgBouncer breaks server-side prepared statements.
        # statement_cache_size=0 disables asyncpg's own cache; the SQLAlchemy
        # asyncpg dialect intercepts prepared_statement_cache_size and disables
        # its prepared-statement wrapper cache.
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_cache_size"] = 0
    return connect_args


def _make_engine(url: str, role: str, *, is_pooler: bool):
    """Create a role-specific async engine (serving or background)."""
    from sqlalchemy.ext.asyncio import create_async_engine

    if role == "background":
        # 2/0 left no headroom: refresh_all holds one connection for its own
        # sync/rollup session for the whole cycle, the snapshot fan-out needs
        # one more even at concurrency=1, and a retry (snap_retries=3) can
        # briefly need a second before the first is released -- 3 connections
        # exactly at the ceiling. 4+1 overflow gives slack for that overlap.
        pool_size = int(os.environ.get("ECONOMICS_BG_DB_POOL_SIZE", "4"))
        max_overflow = int(os.environ.get("ECONOMICS_BG_DB_MAX_OVERFLOW", "1"))
        pool_timeout = int(os.environ.get("ECONOMICS_BG_DB_POOL_TIMEOUT", "60"))
    else:
        pool_size = int(os.environ.get("ECONOMICS_DB_POOL_SIZE", "3"))
        max_overflow = int(os.environ.get("ECONOMICS_DB_MAX_OVERFLOW", "2"))
        pool_timeout = int(os.environ.get("ECONOMICS_DB_POOL_TIMEOUT", "5"))

    return create_async_engine(
        url,
        echo=False,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_timeout=pool_timeout,
        # LIFO: reuse the hottest connection so idle overflow conns age out and
        # get closed — fewer sustained server slots on the shared 50-conn PG.
        pool_use_lifo=True,
        connect_args=_build_connect_args(role, is_pooler=is_pooler),
    )


def create_engine(database_url: str | None = None):
    """Create the SERVING async engine and session factory. Called from lifespan.

    Returns (engine, session_maker) on success, or (None, None) when no URL is
    available so the service boots without Postgres. Preserves the historic
    signature: callers still receive the serving engine + maker.

    URL selection: an explicit ``database_url`` argument wins (treated as direct);
    otherwise ``DATABASE_POOLER_URL`` (PgBouncer) is preferred over ``DATABASE_URL``
    for the serving engine. The background engine always uses ``DATABASE_URL``.
    """
    global _engine, _async_session_maker
    if database_url:
        url = database_url
        is_pooler = _is_pooler_url(url)
    else:
        pooler = os.environ.get("DATABASE_POOLER_URL")
        url = pooler or os.environ.get("DATABASE_URL")
        # A pooler is in play when DATABASE_POOLER_URL is set OR the resolved URL
        # itself targets the PgBouncer port (the common case where DATABASE_URL
        # already points at :6432). Detecting the port here is what stops the
        # serving engine from sending the statement_timeout startup param that
        # transaction-mode PgBouncer rejects.
        is_pooler = bool(pooler) or _is_pooler_url(url)

    if not url:
        logger.warning(
            "DATABASE_URL not set — economics metrics cache disabled (passthrough mode). "
            "Set DATABASE_URL to enable persistent 24-hour caching."
        )
        return None, None

    url = _coerce_asyncpg_url(url)
    try:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        _engine = _make_engine(url, "serving", is_pooler=is_pooler)
        _async_session_maker = async_sessionmaker(_engine, expire_on_commit=False)
        logger.info(
            "Economics Postgres SERVING engine initialized (cache enabled, pooler=%s)",
            is_pooler,
        )
        return _engine, _async_session_maker
    except Exception as exc:
        logger.warning(
            "Economics Postgres engine init failed (%s) — cache disabled (passthrough mode).",
            exc,
        )
        return None, None


def create_bg_engine(database_url: str | None = None):
    """Create the BACKGROUND async engine + session factory (direct DATABASE_URL).

    Returns (engine, maker) on success or (None, None) when no URL is available or
    creation fails. The background engine never uses the PgBouncer pooler URL.
    """
    global _bg_engine, _bg_session_maker
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        return None, None
    is_pooler = _is_pooler_url(url)
    url = _coerce_asyncpg_url(url)
    try:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        _bg_engine = _make_engine(url, "background", is_pooler=is_pooler)
        _bg_session_maker = async_sessionmaker(_bg_engine, expire_on_commit=False)
        logger.info("Economics Postgres BACKGROUND engine initialized")
        return _bg_engine, _bg_session_maker
    except Exception as exc:
        logger.warning(
            "Economics Postgres BACKGROUND engine init failed (%s) — background jobs "
            "will fall back to the serving pool.",
            exc,
        )
        return None, None


def get_session_maker():
    """Return the SERVING async session maker, or None if unavailable."""
    return _async_session_maker


def get_bg_session_maker():
    """Return the BACKGROUND async session maker for long-running jobs.

    Lazily creates the background engine on first use. Falls back to the serving
    maker when the background engine cannot be created (so background jobs still
    work — just without pool isolation — and DB-less passthrough still returns
    None the same way get_session_maker() does).
    """
    global _bg_session_maker
    if _bg_session_maker is not None:
        return _bg_session_maker
    create_bg_engine()
    if _bg_session_maker is not None:
        return _bg_session_maker
    return get_session_maker()


def _engine_pool_stats(engine) -> dict[str, Any] | None:
    """Best-effort structured pool status for one engine, or None when absent."""
    if engine is None:
        return None
    pool = getattr(engine, "pool", None)
    if pool is None:
        return None

    def _call(name):
        fn = getattr(pool, name, None)
        if fn is None:
            return None
        try:
            return fn()
        except Exception:  # noqa: BLE001
            return None

    return {
        "size": _call("size"),
        "checked_out": _call("checkedout"),
        "overflow": _call("overflow"),
        "timeout": getattr(pool, "_timeout", None),
    }


def pool_stats() -> dict[str, Any]:
    """Structured pool status for the serving + background engines.

    Returns ``{"enabled": False}`` when no engine exists (passthrough mode).
    """
    if _engine is None and _bg_engine is None:
        return {"enabled": False}
    return {
        "enabled": True,
        "serving": _engine_pool_stats(_engine),
        "background": _engine_pool_stats(_bg_engine),
    }


async def warm_pool(retries: int = 4, base_delay: float = 1.0, *, use_bg: bool = False) -> bool:
    """Open one connection and run SELECT 1 so the pool has a live connection.

    Called before a concurrent snapshot fan-out so we don't trigger several
    cold TLS handshakes at once (which amplifies WinError 121). Retries on
    transient failures. Returns True if the pool is warm, False otherwise.
    Set ``use_bg`` to warm the background pool instead of the serving pool.
    """
    maker = get_bg_session_maker() if use_bg else get_session_maker()
    if maker is None:
        return False
    import sqlalchemy as sa  # noqa: PLC0415

    for attempt in range(retries):
        try:
            async with maker() as session:
                await session.execute(sa.text("SELECT 1"))
            return True
        except Exception as exc:  # noqa: BLE001
            if not is_transient_db_error(exc) or attempt == retries - 1:
                logger.warning("warm_pool failed (%s)", exc)
                return False
            await asyncio.sleep(base_delay * (2 ** attempt))
    return False


async def run_with_session(
    fn: Callable[[Any], Awaitable[T]],
    *,
    retries: int = 3,
    base_delay: float = 1.5,
    use_bg: bool = False,
) -> T:
    """Open a session and run ``fn(session)``, retrying on transient connect errors.

    The whole unit (open session -> run fn) is retried because the failure
    happens during pool checkout / TLS handshake, before fn does any work. The
    sync/refresh work is idempotent (upserts + DELETE/INSERT), so re-running a
    partially-applied cycle is safe. On a transient failure we dispose the engine
    so half-open connections are dropped before the next attempt.

    ``use_bg=True`` routes the unit through the BACKGROUND engine — long-running
    jobs (refresh, scores sync) use this so they never consume serving slots.
    """
    global _engine, _bg_engine
    if use_bg:
        maker = get_bg_session_maker()
    else:
        maker = get_session_maker()
        if maker is None:
            create_engine()
            maker = get_session_maker()
    if maker is None:
        raise RuntimeError("DATABASE_URL is required for this operation")

    last_exc: BaseException | None = None
    for attempt in range(retries):
        try:
            async with maker() as session:
                return await fn(session)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if not is_transient_db_error(exc) or attempt == retries - 1:
                raise
            logger.warning(
                "transient DB error (attempt %d/%d): %s — retrying",
                attempt + 1, retries, exc,
            )
            try:
                eng = _bg_engine if use_bg else _engine
                if eng is not None:
                    await eng.dispose()
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(base_delay * (2 ** attempt))
    assert last_exc is not None
    raise last_exc


async def keepalive_loop() -> None:
    """Periodically run ``SELECT 1`` to keep one pooled connection warm.

    A fresh connection to a remote PostgreSQL (DNS + TCP + TLS through the
    corporate proxy + auth) costs ~2.2s end-to-end. The pool drops fully idle
    connections, so the first user request after a quiet period otherwise pays
    that cold-connect tax. This loop validates a connection on an interval shorter
    than the typical idle gap, so reads stay on the warm (~3-17ms) path.

    Controlled by env:
      ECONOMICS_KEEPALIVE_ENABLED  default "true"
      ECONOMICS_KEEPALIVE_SECONDS  default 240
    Never raises out of the loop; failures are logged at debug and retried.
    """
    if os.environ.get("ECONOMICS_KEEPALIVE_ENABLED", "true").lower() not in {"1", "true", "yes"}:
        logger.info("db keepalive disabled (ECONOMICS_KEEPALIVE_ENABLED=false)")
        return
    interval = max(30, int(os.environ.get("ECONOMICS_KEEPALIVE_SECONDS", "240")))
    import sqlalchemy as sa  # noqa: PLC0415

    while True:
        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return
        maker = get_session_maker()
        if maker is None:
            continue
        try:
            async with maker() as session:
                await session.execute(sa.text("SELECT 1"))
            logger.debug("db keepalive ok")
        except asyncio.CancelledError:
            return
        except Exception as exc:  # noqa: BLE001
            logger.debug("db keepalive failed (%s)", exc)


async def dispose_engine():
    """Dispose both engines on shutdown (no-op if never initialized)."""
    global _engine, _async_session_maker, _bg_engine, _bg_session_maker
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _async_session_maker = None
    if _bg_engine is not None:
        await _bg_engine.dispose()
        _bg_engine = None
        _bg_session_maker = None


async def apply_project_scope(session, project_key: str) -> None:
    """Set the per-transaction RLS GUC app.project_key (see migration 0011).

    Uses set_config(..., is_local=true) so the setting is scoped to the current
    transaction only -- safe under PgBouncer transaction pooling (a session-level
    SET would leak across pooled clients). No-op-safe: call inside a txn before
    reads once FORCE RLS enforcement is enabled.
    """
    import sqlalchemy as sa  # local import; module already imports lazily elsewhere
    await session.execute(
        sa.text("SELECT set_config('app.project_key', :pk, true)"),
        {"pk": project_key or ""},
    )
