"""Unit tests for compression cache layer (OPT-03 D-12).

Tests caching logic, TTL handling, and error gracefully degradation.
Uses AsyncMock for Redis to avoid dependency on running Redis instance.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.routers.compression_cache import (
    CacheKey,
    CompressionCache,
    CompressionCacheEntry,
)


class TestCacheKey:
    """Test cache key generation."""

    def test_cache_key_deterministic(self):
        """Same text always produces same key."""
        text = "This is a test prompt for compression."
        key1 = CacheKey.for_prompt(text)
        key2 = CacheKey.for_prompt(text)
        assert key1 == key2

    def test_cache_key_prefix(self):
        """Cache key has correct prefix."""
        text = "test"
        key = CacheKey.for_prompt(text)
        assert key.startswith("aep:compression:")

    def test_cache_key_unique_per_text(self):
        """Different texts produce different keys."""
        key1 = CacheKey.for_prompt("text1")
        key2 = CacheKey.for_prompt("text2")
        assert key1 != key2

    def test_cache_key_hash_is_stable(self):
        """Hash is deterministic (SHA256)."""
        import hashlib

        text = "stable test"
        expected_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        key = CacheKey.for_prompt(text)
        assert expected_digest in key


class TestCompressionCacheEntry:
    """Test cache entry serialization."""

    def test_entry_to_json(self):
        """Entry serializes to valid JSON."""
        entry = CompressionCacheEntry(
            compressed_tokens=50,
            ratio=0.5,
            compressed_text="compressed prompt",
        )
        json_str = entry.to_json()
        assert "compressed_tokens" in json_str
        assert "50" in json_str
        assert "0.5" in json_str

    def test_entry_from_json(self):
        """Entry deserializes from JSON."""
        original = CompressionCacheEntry(
            compressed_tokens=50, ratio=0.5, compressed_text="test"
        )
        json_str = original.to_json()
        restored = CompressionCacheEntry.from_json(json_str)
        assert restored.compressed_tokens == 50
        assert restored.ratio == 0.5
        assert restored.compressed_text == "test"

    def test_entry_round_trip(self):
        """Entry survives serialization round-trip."""
        original = CompressionCacheEntry(
            compressed_tokens=123, ratio=0.456, compressed_text="long prompt text"
        )
        json_str = original.to_json()
        restored = CompressionCacheEntry.from_json(json_str)
        assert restored.compressed_tokens == original.compressed_tokens
        assert restored.ratio == original.ratio
        assert restored.compressed_text == original.compressed_text


@pytest.mark.asyncio
class TestCompressionCache:
    """Test Redis compression cache."""

    @pytest.fixture
    def mock_redis(self):
        """Mock async Redis client."""
        return AsyncMock()

    async def test_cache_get_hit(self, mock_redis):
        """Cache hit returns entry."""
        import json

        cache = CompressionCache(mock_redis, ttl_seconds=604800)  # 7 days
        entry_data = json.dumps(
            {
                "compressed_tokens": 50,
                "ratio": 0.5,
                "text": "compressed",
            }
        )
        mock_redis.get = AsyncMock(return_value=entry_data.encode("utf-8"))

        result = await cache.get("test prompt")
        assert result is not None
        assert result.compressed_tokens == 50
        assert result.ratio == 0.5

    async def test_cache_get_miss(self, mock_redis):
        """Cache miss returns None."""
        cache = CompressionCache(mock_redis)
        mock_redis.get = AsyncMock(return_value=None)

        result = await cache.get("nonexistent prompt")
        assert result is None

    async def test_cache_get_error_handling(self, mock_redis):
        """Cache errors are logged and treated as miss."""
        cache = CompressionCache(mock_redis)
        mock_redis.get = AsyncMock(side_effect=Exception("Redis error"))

        result = await cache.get("test prompt")
        assert result is None

    async def test_cache_set_success(self, mock_redis):
        """Cache set stores entry with TTL."""
        cache = CompressionCache(mock_redis, ttl_seconds=604800)
        mock_redis.set = AsyncMock(return_value=True)

        result = await cache.set(
            "test prompt",
            compressed_tokens=50,
            ratio=0.5,
            compressed_text="compressed",
        )
        assert result is True

        # Verify set called with TTL
        call_args = mock_redis.set.call_args
        assert call_args.kwargs["ex"] == 604800

    async def test_cache_set_error_handling(self, mock_redis):
        """Cache set errors are logged; function returns False."""
        cache = CompressionCache(mock_redis)
        mock_redis.set = AsyncMock(side_effect=Exception("Redis error"))

        result = await cache.set(
            "test prompt",
            compressed_tokens=50,
            ratio=0.5,
            compressed_text="compressed",
        )
        assert result is False

    async def test_cache_ttl_default(self):
        """Default TTL is 7 days."""
        mock_redis = AsyncMock()
        cache = CompressionCache(mock_redis)
        assert cache.ttl_seconds == 7 * 24 * 60 * 60

    async def test_cache_ttl_custom(self):
        """Custom TTL is respected."""
        mock_redis = AsyncMock()
        cache = CompressionCache(mock_redis, ttl_seconds=3600)
        assert cache.ttl_seconds == 3600

    async def test_cache_get_key_hashing(self, mock_redis):
        """Cache key is hashed (not raw prompt)."""
        cache = CompressionCache(mock_redis)
        mock_redis.get = AsyncMock(return_value=None)

        await cache.get("test prompt")
        call_args = mock_redis.get.call_args
        key_arg = call_args[0][0]
        # Key should start with prefix and contain hash
        assert key_arg.startswith("aep:compression:")
        assert len(key_arg) > len("aep:compression:")

    async def test_cache_entry_json_decode_bytes(self, mock_redis):
        """Cache handles both string and bytes JSON."""
        cache = CompressionCache(mock_redis)
        import json

        entry_data = json.dumps(
            {
                "compressed_tokens": 50,
                "ratio": 0.5,
                "text": "test",
            }
        )
        # Return as bytes (typical Redis behavior)
        mock_redis.get = AsyncMock(return_value=entry_data.encode("utf-8"))

        result = await cache.get("test prompt")
        assert result is not None
        assert result.compressed_tokens == 50
