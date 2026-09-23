"""Unit tests for cache_control_hook cold-start resilience: merge-not-overwrite.

Verifies that a Postgres (re)load NEVER clobbers Control-Plane-pushed state that
is already present in the in-memory dicts. Control Plane is LiteLLM-first, so a
reload can read staler rows than what CP already pushed — the reload must only
fill missing keys.

asyncpg is mocked; no real Postgres required.
"""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from hooks import cache_control_hook as cc


@pytest.fixture(autouse=True)
def _clean_dicts():
    """Reset the module-level dicts before and after each test."""
    cc._feature_cache_config.clear()
    cc._feature_compression_config.clear()
    cc._feature_model_override.clear()
    yield
    cc._feature_cache_config.clear()
    cc._feature_compression_config.clear()
    cc._feature_model_override.clear()


def test_merge_fill_only_adds_missing_keys():
    target = {"a": 1}
    added = cc._merge_fill(target, {"a": 999, "b": 2, "c": 3})
    assert added == 2
    assert target == {"a": 1, "b": 2, "c": 3}  # existing "a" untouched


def test_merge_fill_empty_target_full_load():
    target: dict = {}
    added = cc._merge_fill(target, {"x": 10, "y": 20})
    assert added == 2
    assert target == {"x": 10, "y": 20}


def _mock_conn(cache_rows=None, comp_rows=None, override_rows=None):
    conn = MagicMock()

    async def _fetch(sql, *args):
        s = sql.lower()
        if "feature_cache_settings" in s:
            return cache_rows or []
        if "feature_compression_settings" in s:
            return comp_rows or []
        if "feature_model_overrides" in s:
            return override_rows or []
        return []

    conn.fetch = AsyncMock(side_effect=_fetch)
    conn.close = AsyncMock()
    return conn


async def test_attempt_load_does_not_overwrite_cp_push(monkeypatch):
    """A CP-pushed cache entry must survive a subsequent DB reload with staler data."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@localhost/db")

    # Simulate a live Control Plane push already in memory (newer than DB).
    cc._feature_cache_config["proj1:featA"] = {"similarity_threshold": 0.99, "ttl": 120}
    cc._feature_model_override["proj1:featB"] = "tier-low"

    # DB returns STALER rows: an old threshold for featA, plus a brand-new featC.
    cache_rows = [
        {"project_key": "proj1", "feature": "featA", "similarity_threshold": 0.80, "ttl": 3600},
        {"project_key": "proj1", "feature": "featC", "similarity_threshold": 0.90, "ttl": 1800},
    ]
    override_rows = [
        {"project_key": "proj1", "feature": "featB", "override_model": "tier-mid"},
    ]
    conn = _mock_conn(cache_rows=cache_rows, override_rows=override_rows)

    with patch("asyncpg.connect", AsyncMock(return_value=conn)):
        ok = await cc._attempt_load()

    assert ok is True
    # CP push preserved, NOT overwritten by staler DB row.
    assert cc._feature_cache_config["proj1:featA"] == {"similarity_threshold": 0.99, "ttl": 120}
    # New DB-only key filled in.
    assert cc._feature_cache_config["proj1:featC"]["similarity_threshold"] == 0.90
    # CP model override preserved, not clobbered by staler DB override.
    assert cc._feature_model_override["proj1:featB"] == "tier-low"


async def test_attempt_load_returns_false_on_connect_failure(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@localhost/db")
    with patch("asyncpg.connect", AsyncMock(side_effect=OSError("connection refused"))):
        ok = await cc._attempt_load()
    assert ok is False


async def test_attempt_load_skips_when_no_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    ok = await cc._attempt_load()
    assert ok is True  # nothing to load, treated as done
