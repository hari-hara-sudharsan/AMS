"""Unit tests for database.create_engine tuning (connection-budget hardening).

These tests patch sqlalchemy's create_async_engine so no real connection is made;
they assert the pool/connect_args kwargs the Control Plane passes.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import database


def _call(env: dict, database_url: str | None = None):
    with patch.dict("os.environ", env, clear=True):
        with patch("database.create_async_engine", return_value=MagicMock()) as mock_cae:
            with patch("database.async_sessionmaker", return_value=MagicMock()):
                database.create_engine(database_url)
    _, kwargs = mock_cae.call_args
    url = mock_cae.call_args.args[0]
    return url, kwargs


def test_default_pool_kwargs():
    url, kwargs = _call({"DATABASE_URL": "postgresql://u:p@localhost/aep"})
    assert kwargs["pool_size"] == 3
    assert kwargs["max_overflow"] == 2
    assert kwargs["pool_pre_ping"] is True
    assert kwargs["pool_recycle"] == 300
    assert kwargs["pool_timeout"] == 5
    assert url.startswith("postgresql+asyncpg://")


def test_server_settings_application_name_and_statement_timeout():
    _, kwargs = _call({"DATABASE_URL": "postgresql://u:p@localhost/aep"})
    ss = kwargs["connect_args"]["server_settings"]
    assert ss["application_name"] == "aep-control-plane"
    assert ss["statement_timeout"] == "15000"
    # No pooler → asyncpg prepared-statement cache stays default (key absent).
    assert "statement_cache_size" not in kwargs["connect_args"]


def test_statement_timeout_override_is_string():
    _, kwargs = _call(
        {
            "DATABASE_URL": "postgresql://u:p@localhost/aep",
            "CONTROL_PLANE_STATEMENT_TIMEOUT_MS": "30000",
        }
    )
    assert kwargs["connect_args"]["server_settings"]["statement_timeout"] == "30000"


def test_pool_knobs_from_env():
    _, kwargs = _call(
        {
            "DATABASE_URL": "postgresql://u:p@localhost/aep",
            "CONTROL_PLANE_DB_POOL_SIZE": "5",
            "CONTROL_PLANE_DB_MAX_OVERFLOW": "4",
            "CONTROL_PLANE_DB_POOL_TIMEOUT": "10",
        }
    )
    assert kwargs["pool_size"] == 5
    assert kwargs["max_overflow"] == 4
    assert kwargs["pool_timeout"] == 10


def test_pooler_url_disables_statement_cache():
    url, kwargs = _call(
        {
            "DATABASE_URL": "postgresql://u:p@localhost:5432/aep",
            "DATABASE_POOLER_URL": "postgresql://u:p@host:6432/aep",
        }
    )
    assert ":6432" in url  # runtime engine uses the pooler
    assert kwargs["connect_args"]["statement_cache_size"] == 0


def test_explicit_arg_bypasses_pooler():
    # An explicit database_url (e.g. tests) must NOT be overridden by the pooler.
    url, kwargs = _call(
        {
            "DATABASE_URL": "postgresql://u:p@localhost:5432/aep",
            "DATABASE_POOLER_URL": "postgresql://u:p@host:6432/aep",
        },
        database_url="postgresql://u:p@direct:5432/aep",
    )
    assert ":6432" not in url
    assert "statement_cache_size" not in kwargs["connect_args"]
