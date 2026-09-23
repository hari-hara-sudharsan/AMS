"""Shared asyncpg DSN normalization for the Action-Item Engine.

Factored out of ``main.py`` so both the pool (``main.lifespan``) and the
dedicated scheduler advisory-lock connection (``scheduler.acquire_scheduler_lock``)
apply the SAME normalization — strip ``ssl=require``/``sslmode=require`` from the
query string and surface it as an ``ssl=True`` flag for ``asyncpg``.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def normalize_asyncpg_pool_url(database_url: str) -> tuple[str, bool | None]:
    """Return an asyncpg URL and SSL flag for local Docker or TLS-requiring managed PostgreSQL."""
    parts = urlsplit(database_url)
    query = []
    db_ssl: bool | None = None

    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key in {"ssl", "sslmode"} and value in {"require", "true", "1"}:
            db_ssl = True
        else:
            query.append((key, value))

    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
    return url, db_ssl
