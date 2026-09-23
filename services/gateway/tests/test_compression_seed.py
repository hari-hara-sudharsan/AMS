"""Regression: /internal/compression/update pre-warms the compression cache.

The AIE eval pipeline compresses the feature's system prompt and quality-scores
it BEFORE the user is allowed to apply the action item. That evaluated artifact
must be USED after apply, not discarded: CP forwards it in the gateway push and
the gateway seeds its L1 (+ Redis) compression cache so the first production
request is a cache hit instead of a fresh (slow, ~14s for 15K chars) compressor
call.
"""
from __future__ import annotations

import hashlib

import pytest

from hooks.cache_control_hook import (
    CompressionUpdateRequest,
    update_feature_compression,
    _feature_compression_config,
)
import callbacks


ORIGINAL = "RETAIL CREDIT UNDERWRITING OPERATING MANUAL 2026 " * 50
COMPRESSED = "RETAIL CREDIT UNDERWRITING MANUAL 2026 " * 25


@pytest.fixture(autouse=True)
def _clean_state():
    _feature_compression_config.pop("retail-banking:loan-application", None)
    yield
    _feature_compression_config.pop("retail-banking:loan-application", None)
    digest = hashlib.sha256(ORIGINAL.encode("utf-8")).hexdigest()
    callbacks._sys_prompt_l1.pop(f"aep:sys-compression:loan-application:{digest}", None)


@pytest.mark.asyncio
async def test_update_with_seed_populates_l1_cache():
    body = CompressionUpdateRequest(
        project="retail-banking",
        feature="loan-application",
        enabled=True,
        original_text=ORIGINAL,
        compressed_text=COMPRESSED,
        compressed_tokens=1200,
        ratio=0.6,
    )
    resp = await update_feature_compression(body)

    assert resp["ok"] is True
    assert resp["seeded"] is True
    assert _feature_compression_config.get("retail-banking:loan-application") == {"enabled": True}

    # Seed must be keyed EXACTLY like the runtime lookup in
    # _apply_system_compression: feature + sha256 of the ORIGINAL prompt.
    digest = hashlib.sha256(ORIGINAL.encode("utf-8")).hexdigest()
    key = f"aep:sys-compression:loan-application:{digest}"
    assert callbacks._sys_prompt_l1.get(key) == COMPRESSED


@pytest.mark.asyncio
async def test_update_without_seed_still_enables():
    body = CompressionUpdateRequest(
        project="retail-banking", feature="loan-application", enabled=True
    )
    resp = await update_feature_compression(body)
    assert resp["ok"] is True
    assert resp["seeded"] is False
    assert _feature_compression_config.get("retail-banking:loan-application") == {"enabled": True}


@pytest.mark.asyncio
async def test_disable_clears_flag_and_never_seeds():
    body = CompressionUpdateRequest(
        project="retail-banking",
        feature="loan-application",
        enabled=False,
        original_text=ORIGINAL,
        compressed_text=COMPRESSED,
    )
    resp = await update_feature_compression(body)
    assert resp["seeded"] is False
    assert "retail-banking:loan-application" not in _feature_compression_config
