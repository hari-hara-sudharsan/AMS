"""Integration tests for compression hook with caching (OPT-03 D-12).

Tests the full flow: eligibility check -> cache lookup -> compression -> cache store
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gateway.callbacks import AEPCompressionLogger


@pytest.mark.asyncio
class TestAEPCompressionLoggerWithCache:
    """Test compression logger with Redis caching."""

    async def test_compression_hook_requires_eval_cleared(self):
        """Compression is skipped if eval_cleared is False."""
        logger = AEPCompressionLogger()
        logger.cache = None  # No cache

        data = {
            "messages": [{"role": "user", "content": "test prompt"}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": False,
            },
        }

        result = await logger.async_pre_call_hook(
            user_api_key_dict=None,
            cache=None,
            data=data,
            call_type="completion",
        )
        # Should return unmodified data
        assert result["litellm_params"]["aep_eval_cleared"] is False

    async def test_compression_hook_requires_compress_enabled(self):
        """Compression is skipped if aep_compress_enabled is False."""
        logger = AEPCompressionLogger()
        logger.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt"}],
            "litellm_params": {
                "aep_compress_enabled": False,
                "aep_eval_cleared": True,
            },
        }

        result = await logger.async_pre_call_hook(
            user_api_key_dict=None,
            cache=None,
            data=data,
            call_type="completion",
        )
        # Should return unmodified data
        assert result == data

    async def test_compression_hook_skips_non_completion_calls(self):
        """Compression is skipped for non-completion call types."""
        logger = AEPCompressionLogger()
        logger.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt"}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        result = await logger.async_pre_call_hook(
            user_api_key_dict=None,
            cache=None,
            data=data,
            call_type="embedding",  # Not a completion call
        )
        # Should return unmodified data
        assert result == data

    async def test_compression_hook_cache_hit(self):
        """Cache hit returns cached compressed text without calling compressor."""
        logger = AEPCompressionLogger()

        # Mock cache with a hit
        mock_cache = AsyncMock()
        cached_entry = MagicMock()
        cached_entry.compressed_text = "cached compressed text"
        cached_entry.ratio = 0.5
        cached_entry.compressed_tokens = 50
        mock_cache.get = AsyncMock(return_value=cached_entry)
        logger.cache = mock_cache

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 1000}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        result = await logger.async_pre_call_hook(
            user_api_key_dict=None,
            cache=None,
            data=data,
            call_type="completion",
        )

        # Should use cached text
        assert result["messages"][-1]["content"] == "cached compressed text"
        # Cache hit count should increase
        assert logger.cache_hit_count == 1

    @patch("gateway.callbacks.httpx.AsyncClient")
    async def test_compression_hook_cache_miss_then_store(self, mock_client_class):
        """Cache miss calls compressor and stores result."""
        logger = AEPCompressionLogger()

        # Mock cache with a miss
        mock_cache = AsyncMock()
        mock_cache.get = AsyncMock(return_value=None)
        mock_cache.set = AsyncMock(return_value=True)
        logger.cache = mock_cache

        # Mock compressor response
        mock_response = AsyncMock()
        mock_response.json.return_value = {
            "compressed_text": "compressed prompt",
            "original_tokens": 100,
            "compressed_tokens": 50,
            "ratio_achieved": 0.5,
        }
        mock_response.raise_for_status = AsyncMock()

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 1000}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        result = await logger.async_pre_call_hook(
            user_api_key_dict=None,
            cache=None,
            data=data,
            call_type="completion",
        )

        # Should use compressor result
        assert result["messages"][-1]["content"] == "compressed prompt"
        # Cache miss count should increase
        assert logger.cache_miss_count == 1
        # Cache should be updated
        mock_cache.set.assert_called_once()

    async def test_compression_hook_compressor_timeout_fallback(self):
        """Timeout falling back to uncompressed message."""
        logger = AEPCompressionLogger()
        logger.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 1000}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock AsyncClient to raise timeout
        with patch("gateway.callbacks.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            import httpx

            mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            mock_client_class.return_value = mock_client

            result = await logger.async_pre_call_hook(
                user_api_key_dict=None,
                cache=None,
                data=data,
                call_type="completion",
            )

            # Should return unmodified data on timeout
            assert result["messages"][-1]["content"] == "test prompt " * 1000

    async def test_compression_hook_stores_metadata(self):
        """Compression metadata is stored in litellm_params."""
        logger = AEPCompressionLogger()
        logger.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 1000}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock AsyncClient
        with patch("gateway.callbacks.httpx.AsyncClient") as mock_client_class:
            mock_response = AsyncMock()
            mock_response.json.return_value = {
                "compressed_text": "compressed",
                "original_tokens": 100,
                "compressed_tokens": 50,
                "ratio_achieved": 0.5,
            }
            mock_response.raise_for_status = AsyncMock()

            mock_client = AsyncMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client_class.return_value = mock_client

            result = await logger.async_pre_call_hook(
                user_api_key_dict=None,
                cache=None,
                data=data,
                call_type="completion",
            )

            # Check metadata is stored (not litellm_params -- that would be
            # forwarded to the provider and rejected by Azure)
            meta = result["metadata"]
            assert meta.get("aep_compression_ratio") == 0.5
            assert meta.get("aep_compression_tokens_saved") == 50
            assert meta.get("aep_compression_original_tokens") == 100

    async def test_compression_hook_cache_hit_metadata(self):
        """Cache hit also stores compression metadata."""
        logger = AEPCompressionLogger()

        # Mock cache with a hit
        mock_cache = AsyncMock()
        cached_entry = MagicMock()
        cached_entry.compressed_text = "cached text"
        cached_entry.ratio = 0.4
        cached_entry.compressed_tokens = 60
        mock_cache.get = AsyncMock(return_value=cached_entry)
        logger.cache = mock_cache

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 1000}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        result = await logger.async_pre_call_hook(
            user_api_key_dict=None,
            cache=None,
            data=data,
            call_type="completion",
        )

        # Check metadata is stored even on cache hit
        meta = result["metadata"]
        assert meta.get("aep_compression_ratio") == 0.4
