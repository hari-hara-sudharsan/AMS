"""Alembic async env.py — uses async_engine_from_config + NullPool bridging.
 
CRITICAL: import models.orm BEFORE Base.metadata is read.
Without this import, autogenerate produces empty migrations (Pitfall 2).
"""
import asyncio
import os
import sys
from logging.config import fileConfig
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
 
# asyncpg SSL handshake deadlocks on Windows ProactorEventLoop (WinError 121).
# Force SelectorEventLoop for the migration run only.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
 
# Use Windows system certificate store (includes Zscaler/corporate CA) so that
# asyncpg TLS connections through a corporate proxy are not rejected.
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass
 
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config
 
from alembic import context
 
# Make service root importable when alembic runs from migrations/ directory
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
 
# MUST import all ORM model modules BEFORE Base.metadata (Pitfall 2)
import models.orm  # noqa: F401 — registers all 7 __tablename__ classes
from models.orm import Base
 
# Alembic config object
config = context.config
 
# Override sqlalchemy.url from DATABASE_URL env var at runtime
database_url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL", "")
_connect_args: dict = {}
if database_url:
    parts = urlsplit(database_url)
    query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key in {"ssl", "sslmode"} and value in {"require", "true", "1"}:
            _connect_args = {"ssl": True}
        else:
            query.append((key, value))
    scheme = "postgresql+asyncpg" if parts.scheme == "postgresql" else parts.scheme
    config.set_main_option(
        "sqlalchemy.url",
        urlunsplit((scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)),
    )
 
# Logging config from alembic.ini
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
 
target_metadata = Base.metadata
 
 
def do_run_migrations(connection):
    """Run migrations synchronously (called via connection.run_sync)."""
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()
 
 
async def run_async_migrations():
    """Run migrations using async engine with NullPool (prevents connection pool leaks).
 
    Retries up to 3 times with 3s sleep to handle TooManyConnectionsError after a
    dirty shutdown where asyncpg pools were not drained cleanly (common on Windows).
    """
    import asyncpg  # noqa: PLC0415
 
    for attempt in range(1, 4):
        connectable = async_engine_from_config(
            config.get_section(config.config_ini_section, {}),
            prefix="sqlalchemy.",
            poolclass=pool.NullPool,
            connect_args=_connect_args,
        )
        try:
            async with connectable.connect() as connection:
                await connection.run_sync(do_run_migrations)
            await connectable.dispose()
            return
        except asyncpg.TooManyConnectionsError as exc:
            await connectable.dispose()
            if attempt < 3:
                print(f"[alembic] TooManyConnectionsError (attempt {attempt}/3) — retrying in 3s…")
                await asyncio.sleep(3)
            else:
                raise
 
 
def run_migrations_offline() -> None:
    """Generate SQL without DB connection (for review/dry-run)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
 
 
def run_migrations_online() -> None:
    """Run migrations against live DB."""
    asyncio.run(run_async_migrations())
 
 
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()