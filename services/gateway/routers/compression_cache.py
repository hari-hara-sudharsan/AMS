"""Compression cache layer using Redis for prompt deduplication.

OPT-03 D-12: Redis cache for {prompt_hash → {compressed_tokens, ratio}} with:
  - TTL: 7 days (prompts stable over week)
  - LRU eviction: 1GB max memory
  - Hit rate target: >70% on repeated prompts

Cache key format: "aep:compression:{sha256_hex}"
Cache value: JSON encoded {"compressed_tokens": int, "ratio": float, "text": str}

This module provides:
  - CacheKey: hash function for prompt deduplication
  - CompressionCache: get/set interface with TTL and error handling
  - Metrics: cache hit/miss tracking (optional, logged)
"""
from __future__ import annotations

import hashlib
import inspect
import json
import logging
from typing import Optional

import redis

logger = logging.getLogger(__name__)


class CacheKey:
    """Generate stable cache keys for prompts.

    Uses SHA256(text) to avoid storing the full prompt as key.
    Deterministic: same text always produces same key.
    """

    @staticmethod
    def for_prompt(text: str) -> str:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return f"aep:compression:{digest}"

    @staticmethod
    def for_system_prompt(feature: str, text: str) -> str:
        """Key for system prompt compression — scoped by feature + content hash.

        Content-hash keying means a changed system prompt automatically misses
        cache and gets recompressed; old keys are orphaned but harmless.
        """
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return f"aep:sys-compression:{feature}:{digest}"


class CompressionCacheEntry:
    """Entry stored in compression cache."""

    def __init__(
        self, compressed_tokens: int, ratio: float, compressed_text: str
    ):
        self.compressed_tokens = compressed_tokens
        self.ratio = ratio
        self.compressed_text = compressed_text

    def to_json(self) -> str:
        """Serialize to JSON for Redis storage."""
        return json.dumps(
            {
                "compressed_tokens": self.compressed_tokens,
                "ratio": self.ratio,
                "text": self.compressed_text,
            }
        )

    @staticmethod
    def from_json(data: str) -> CompressionCacheEntry:
        """Deserialize from JSON."""
        parsed = json.loads(data)
        return CompressionCacheEntry(
            compressed_tokens=parsed["compressed_tokens"],
            ratio=parsed["ratio"],
            compressed_text=parsed["text"],
        )


class CompressionCache:
    """Wrapper around Redis for compression result caching.

    Usage:
        cache = CompressionCache(redis_client)

        # Get cached compression
        entry = await cache.get(prompt_text)
        if entry:
            use(entry.compressed_text, entry.ratio)

        # Store compression result
        await cache.set(
            prompt_text,
            compressed_tokens=50,
            ratio=0.5,
            compressed_text="...",
        )

    System prompt compression uses separate get_system/set_system methods with
    no TTL (persist indefinitely). Content-hash keying handles invalidation when
    the system prompt changes.
    """

    # Default 7-day TTL per D-12
    DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60

    def __init__(
        self,
        redis_client: redis.Redis | redis.asyncio.Redis,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ):
        """Initialize cache with Redis client.

        Args:
            redis_client: redis-py or redis.asyncio client
            ttl_seconds: TTL for cache entries (default 7 days)
        """
        self.client = redis_client
        self.ttl_seconds = ttl_seconds

    async def get(self, prompt_text: str) -> Optional[CompressionCacheEntry]:
        """Get cached compression result for prompt.

        Returns None if not found or Redis error occurs.
        Does not raise exceptions — errors are logged and treated as cache miss.
        """
        cache_key = CacheKey.for_prompt(prompt_text)

        try:
            data = self.client.get(cache_key)
            if inspect.isawaitable(data):
                data = await data
            else:
                logger.warning(
                    "CompressionCache.get called with sync client; returning None"
                )
                return None

            if data is None:
                return None

            # Decode bytes to string if needed
            if isinstance(data, bytes):
                data = data.decode("utf-8")

            entry = CompressionCacheEntry.from_json(data)
            logger.debug("compression_cache: hit for key %s", cache_key)
            return entry

        except Exception as exc:
            logger.warning("compression_cache: get failed (%s); treating as miss", exc)
            return None

    async def set(
        self,
        prompt_text: str,
        compressed_tokens: int,
        ratio: float,
        compressed_text: str,
    ) -> bool:
        """Cache compression result for prompt.

        Returns True on success, False on error (error logged, not raised).
        """
        cache_key = CacheKey.for_prompt(prompt_text)
        entry = CompressionCacheEntry(
            compressed_tokens=compressed_tokens,
            ratio=ratio,
            compressed_text=compressed_text,
        )

        try:
            if hasattr(self.client, "set"):
                result = self.client.set(
                    cache_key,
                    entry.to_json(),
                    ex=self.ttl_seconds,
                )
            else:
                result = self.client.setex(
                    cache_key, self.ttl_seconds, entry.to_json()
                )
            if inspect.isawaitable(result):
                await result
            else:
                logger.warning(
                    "CompressionCache.set called with sync client; skipping set"
                )
                return False

            logger.debug("compression_cache: set key %s (ttl=%ds)", cache_key, self.ttl_seconds)
            return True

        except Exception as exc:
            logger.warning("compression_cache: set failed (%s)", exc)
            return False

    async def get_system(
        self, feature: str, prompt_text: str
    ) -> Optional[CompressionCacheEntry]:
        """Get cached system prompt compression result.

        No TTL on system prompt entries — they persist until evicted by Redis LRU.
        Returns None on miss or error.
        """
        cache_key = CacheKey.for_system_prompt(feature, prompt_text)
        try:
            if hasattr(self.client, "get") and hasattr(self.client.get, "__await__"):
                data = await self.client.get(cache_key)
            else:
                return None
            if data is None:
                return None
            if isinstance(data, bytes):
                data = data.decode("utf-8")
            entry = CompressionCacheEntry.from_json(data)
            logger.debug("compression_cache: sys-prompt hit for key %s", cache_key)
            return entry
        except Exception as exc:
            logger.warning("compression_cache: get_system failed (%s); treating as miss", exc)
            return None

    async def set_system(
        self,
        feature: str,
        prompt_text: str,
        compressed_tokens: int,
        ratio: float,
        compressed_text: str,
    ) -> bool:
        """Cache system prompt compression result with no expiry.

        Stored indefinitely — content-hash key means a changed system prompt
        naturally misses cache without any explicit invalidation.
        """
        cache_key = CacheKey.for_system_prompt(feature, prompt_text)
        entry = CompressionCacheEntry(
            compressed_tokens=compressed_tokens,
            ratio=ratio,
            compressed_text=compressed_text,
        )
        try:
            if hasattr(self.client, "set") and hasattr(self.client.set, "__await__"):
                await self.client.set(cache_key, entry.to_json())
            else:
                return False
            logger.debug("compression_cache: set sys-prompt key %s (no-expiry)", cache_key)
            return True
        except Exception as exc:
            logger.warning("compression_cache: set_system failed (%s)", exc)
            return False
