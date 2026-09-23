"""SQLAlchemy async engine and session factory.

Single module for engine/session configuration — imported by main.py lifespan
and by Alembic env.py (via create_async_engine with NullPool for migrations).
"""
from __future__ import annotations

import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Engine and session maker are module-level but not initialized until create_engine() is called.
# main.py lifespan calls create_engine() at startup.
_engine = None
_async_session_maker: async_sessionmaker | None = None


# Managed PostgreSQL offerings conventionally expose a built-in PgBouncer on port
# 6432 (the direct PostgreSQL port is 5432). Transaction-mode PgBouncer REJECTS unknown
# startup parameters (e.g. ``statement_timeout``) with
# ``ProtocolViolationError: unsupported startup parameter``. We must therefore
# detect a pooler URL even when it arrives via plain ``DATABASE_URL`` (not
# ``DATABASE_POOLER_URL``) so the connect args drop the incompatible startup
# param and disable prepared-statement caching. Override with ``AEP_PGBOUNCER_PORT``.
_PGBOUNCER_PORT = os.environ.get("AEP_PGBOUNCER_PORT", "6432")


def _is_pooler_url(url: str | None) -> bool:
    """True when the URL points at a PgBouncer transaction pooler (by port)."""
    if not url:
        return False
    return f":{_PGBOUNCER_PORT}/" in url or url.endswith(f":{_PGBOUNCER_PORT}")


def normalize_asyncpg_url(database_url: str) -> tuple[str, dict]:
    """Return a SQLAlchemy asyncpg URL plus connect args for local or TLS-requiring PostgreSQL."""
    parts = urlsplit(database_url)
    query = []
    connect_args: dict = {}

    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key in {"ssl", "sslmode"} and value in {"require", "true", "1"}:
            connect_args["ssl"] = True
        else:
            query.append((key, value))

    scheme = "postgresql+asyncpg" if parts.scheme == "postgresql" else parts.scheme
    url = urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    return url, connect_args


def create_engine(database_url: str | None = None):
    """Create async engine and session factory. Called from lifespan.

    Connection budget (shared ~50-slot PostgreSQL server): CP holds at
    most pool_size + max_overflow = 3 + 2 slots. server_settings.application_name
    tags every connection ("aep-control-plane") so pg_stat_activity triage is trivial,
    and statement_timeout fail-fasts runaway queries.

    DATABASE_POOLER_URL (PgBouncer, conventionally port 6432, transaction mode) is
    used for the *runtime* engine when set — asyncpg REQUIRES statement_cache_size=0
    behind a transaction-mode pooler (prepared statements are not safe across pooled
    backends). When unset we fall back to the direct DATABASE_URL.

    NOTE: Alembic migrations (migrations/env.py) read DATABASE_URL directly and must
    ALWAYS stay on the direct connection (port 5432) — never route migrations or
    session-level advisory locks through the transaction-mode pooler.
    """
    global _engine, _async_session_maker

    # Explicit arg wins; otherwise prefer the pooler for the runtime engine, then direct.
    pooler_url = os.environ.get("DATABASE_POOLER_URL")
    effective_url = database_url or pooler_url or os.environ["DATABASE_URL"]
    using_pooler = database_url is None and bool(pooler_url)

    url, connect_args = normalize_asyncpg_url(effective_url)

    # Detect a transaction-mode pooler even when supplied via bare DATABASE_URL
    # (common: DATABASE_URL already points at :6432). Through the pooler the
    # statement_timeout startup param is rejected and server-side prepared
    # statements are unsafe, so both are disabled below.
    is_pooler = using_pooler or _is_pooler_url(effective_url)

    # application_name tags every backend connection. statement_timeout applies
    # ONLY on direct connections — asyncpg forwards it as a startup parameter,
    # which transaction-mode PgBouncer rejects with ProtocolViolationError.
    # Values must be strings (asyncpg server_settings are passed verbatim).
    server_settings = {"application_name": "aep-control-plane"}
    stmt_ms = os.environ.get("CONTROL_PLANE_STATEMENT_TIMEOUT_MS", "15000")
    if not is_pooler and stmt_ms:
        server_settings["statement_timeout"] = stmt_ms
    connect_args["server_settings"] = server_settings
    if is_pooler:
        # Transaction-mode PgBouncer: disable asyncpg's own statement cache and
        # the SQLAlchemy asyncpg dialect's prepared-statement cache.
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_cache_size"] = 0

    _engine = create_async_engine(
        url,
        echo=False,
        connect_args=connect_args,
        pool_size=int(os.environ.get("CONTROL_PLANE_DB_POOL_SIZE", "3")),
        max_overflow=int(os.environ.get("CONTROL_PLANE_DB_MAX_OVERFLOW", "2")),
        pool_pre_ping=True,      # test connection before use; drops dead connections
        pool_recycle=300,        # recycle connections older than 5 min (shared-server hygiene)
        pool_timeout=int(os.environ.get("CONTROL_PLANE_DB_POOL_TIMEOUT", "5")),  # fail-fast on slot exhaustion
    )
    _async_session_maker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine, _async_session_maker
