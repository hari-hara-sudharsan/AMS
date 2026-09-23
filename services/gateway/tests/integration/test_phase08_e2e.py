"""End-to-end integration tests for Phase 08 Wave 4.

Tests the complete flow: query → RouteLLM classification → compression eligibility →
LLMLingua-2 compression → LiteLLM call → trace enrichment

This tests real-like scenarios with mocked external services.
"""
from __future__ import annotations

import json
import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timedelta

# Add paths for imports from gateway and services
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../gateway'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../services/economics'))

import pytest


@pytest.mark.asyncio
class TestPhase08E2ERouting:
    """E2E tests for RouteLLM routing + compression together."""

    async def test_e2e_simple_query_routed_to_tier_mid_without_compression(self):
        """Simple query: routed to tier-mid, no compression needed.

        Expected flow:
        1. Query classified as simple (confidence 0.9) → tier-mid
        2. Compression not eligible (< 2K tokens)
        3. LiteLLM dispatches to tier-mid model
        4. Langfuse trace includes ae_routed_model + ae_router_confidence
        5. No compression metadata in trace
        """
        from routers.route_quality_gate import AEPRouterLogger
        from callbacks import AEPCompressionLogger

        router = AEPRouterLogger()
        compressor = AEPCompressionLogger()

        # Simple question
        data = {
            "messages": [
                {"role": "user", "content": "What is 2+2?"}
            ],
            "model": "gpt-5.6-terra",
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock RouteLLM
        router_response = {
            "confidence": 0.9,
            "routed_model": 1,  # tier-mid
        }

        async def mock_router_post(*args, **kwargs):
            response = AsyncMock()
            response.json = AsyncMock(return_value=router_response)
            response.raise_for_status = AsyncMock()
            return response

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.post = mock_router_post
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            # Step 1: Route the query
            routed_data = await router.async_pre_call_hook(None, None, data, "completion")

        # Step 2: Check routing decision
        assert routed_data["litellm_params"]["ae_routed_model"] == "tier-mid"
        assert routed_data["litellm_params"]["ae_router_confidence"] == 0.9

        # Step 3: Compression should be skipped (short message)
        # No compression should be applied for <2K tokens
        assert routed_data["messages"][-1]["content"] == "What is 2+2?"

        # Step 4: Verify no compression metadata added
        assert "aep_compression_ratio" not in routed_data["litellm_params"]

    async def test_e2e_long_complex_query_with_compression_and_routing(self):
        """Long complex query: routed to tier-high, eligible for compression.

        Expected flow:
        1. Query classified as complex (confidence 0.6) → tier-high
        2. Compression eligible (> 2K tokens)
        3. Cache miss → call compressor
        4. Compression applied (50% reduction)
        5. LiteLLM dispatches with compressed prompt
        6. Langfuse includes ae_routed_model + compression metadata
        """
        from routers.route_quality_gate import AEPRouterLogger
        from callbacks import AEPCompressionLogger

        router = AEPRouterLogger()
        compressor = AEPCompressionLogger()

        # Long prompt sized above the 2000-token compression threshold
        # (chars/4 heuristic: ~11k chars => ~2775 est. tokens).
        long_prompt = "Explain quantum mechanics in detail. " * 300

        data = {
            "messages": [
                {"role": "user", "content": long_prompt}
            ],
            "model": "gpt-5.6-terra",
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock RouteLLM (returns tier-high for complex query)
        router_response = {
            "confidence": 0.6,
            "routed_model": 0,  # tier-high (GPT-4)
        }

        async def mock_router_post(*args, **kwargs):
            response = AsyncMock()
            response.json = AsyncMock(return_value=router_response)
            response.raise_for_status = AsyncMock()
            return response

        # Mock Compressor (returns 50% compressed)
        compressor_response = {
            "compressed_text": "Explain quantum mechanics concisely. " * 100,
            "original_tokens": 5000,
            "compressed_tokens": 2500,
            "ratio_achieved": 0.5,
        }

        async def mock_compressor_post(*args, **kwargs):
            response = AsyncMock()
            response.json = AsyncMock(return_value=compressor_response)
            response.raise_for_status = AsyncMock()
            return response

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_router_class, \
             patch("callbacks.httpx.AsyncClient") as mock_compressor_class:

            # Setup router mock
            mock_router_client = AsyncMock()
            mock_router_client.post = mock_router_post
            mock_router_client.__aenter__ = AsyncMock(return_value=mock_router_client)
            mock_router_client.__aexit__ = AsyncMock(return_value=None)
            mock_router_class.return_value = mock_router_client

            # Setup compressor mock
            mock_compressor_client = AsyncMock()
            mock_compressor_client.post = mock_compressor_post
            mock_compressor_client.__aenter__ = AsyncMock(return_value=mock_compressor_client)
            mock_compressor_client.__aexit__ = AsyncMock(return_value=None)
            mock_compressor_class.return_value = mock_compressor_client

            # Step 1: Route
            routed_data = await router.async_pre_call_hook(None, None, data, "completion")
            assert routed_data["litellm_params"]["ae_routed_model"] == "tier-high"
            assert routed_data["litellm_params"]["ae_router_confidence"] == 0.6

            # Step 2: Compress (simulate compression service available)
            # In real scenario, compression would be called before LiteLLM
            compressed_data = await compressor.async_pre_call_hook(None, None, routed_data, "completion")

        # Step 3: Verify compression was applied
        assert compressed_data["messages"][-1]["content"] == "Explain quantum mechanics concisely. " * 100
        assert compressed_data["metadata"]["aep_compression_ratio"] == 0.5
        assert compressed_data["metadata"]["aep_compression_tokens_saved"] == 2500

    async def test_e2e_cache_hit_on_repeated_prompt(self):
        """Repeated prompt should hit compression cache.

        Expected flow:
        1. First request: cache miss → compress → cache store
        2. Second request: cache hit → use cached compression
        3. Cache hit counter increments
        """
        from gateway.callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()

        # Mock cache
        mock_cache = AsyncMock()
        cached_entry = MagicMock()
        cached_entry.compressed_text = "cached compressed"
        cached_entry.ratio = 0.5
        cached_entry.compressed_tokens = 2500
        mock_cache.get = AsyncMock(return_value=cached_entry)
        mock_cache.set = AsyncMock(return_value=True)
        compressor.cache = mock_cache

        # Each request is an independent dict in production. Build a fresh one per
        # call so the in-place message rewrite from call 1 does not shrink the
        # prompt below the compression threshold for call 2.
        def make_data():
            return {
                "messages": [
                    # Above the 2000-token compression threshold so the cache path runs.
                    {"role": "user", "content": "explain quantum mechanics " * 400}
                ],
                "litellm_params": {
                    "aep_compress_enabled": True,
                    "aep_eval_cleared": True,
                },
            }

        # First call - should hit cache (mocked)
        result1 = await compressor.async_pre_call_hook(None, None, make_data(), "completion")
        assert result1["messages"][-1]["content"] == "cached compressed"
        assert compressor.cache_hit_count == 1

        # Second call - should also hit cache
        result2 = await compressor.async_pre_call_hook(None, None, make_data(), "completion")
        assert result2["messages"][-1]["content"] == "cached compressed"
        assert compressor.cache_hit_count == 2

    async def test_e2e_routing_and_compression_coexist_in_same_request(self):
        """Both routing and compression should work together in one request.

        Expected:
        - ae_routed_model set by router
        - aep_compression_ratio set by compressor
        - Both metadata preserved through the chain
        """
        from routers.route_quality_gate import AEPRouterLogger
        from callbacks import AEPCompressionLogger

        router = AEPRouterLogger()
        compressor = AEPCompressionLogger()
        compressor.cache = None

        long_prompt = "analyze this: " * 700  # > 2000-token compression threshold

        data = {
            "messages": [{"role": "user", "content": long_prompt}],
            "model": "gpt-5.6-terra",
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock both services
        router_response = {"confidence": 0.75, "routed_model": 0}
        compressor_response = {
            "compressed_text": "analyze this concisely",
            "original_tokens": 3000,
            "compressed_tokens": 1500,
            "ratio_achieved": 0.5,
        }

        async def mock_router_post(*args, **kwargs):
            r = AsyncMock()
            r.json = AsyncMock(return_value=router_response)
            r.raise_for_status = AsyncMock()
            return r

        async def mock_compressor_post(*args, **kwargs):
            r = AsyncMock()
            r.json = AsyncMock(return_value=compressor_response)
            r.raise_for_status = AsyncMock()
            return r

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_router_class, \
             patch("callbacks.httpx.AsyncClient") as mock_compressor_class:

            mock_router_client = AsyncMock()
            mock_router_client.post = mock_router_post
            mock_router_client.__aenter__ = AsyncMock(return_value=mock_router_client)
            mock_router_client.__aexit__ = AsyncMock(return_value=None)
            mock_router_class.return_value = mock_router_client

            mock_compressor_client = AsyncMock()
            mock_compressor_client.post = mock_compressor_post
            mock_compressor_client.__aenter__ = AsyncMock(return_value=mock_compressor_client)
            mock_compressor_client.__aexit__ = AsyncMock(return_value=None)
            mock_compressor_class.return_value = mock_compressor_client

            # Chain: route -> compress
            result = await router.async_pre_call_hook(None, None, data, "completion")
            result = await compressor.async_pre_call_hook(None, None, result, "completion")

        # Both metadata should be present
        assert result["litellm_params"]["ae_routed_model"] == "tier-high"
        assert result["litellm_params"]["ae_router_confidence"] == 0.75
        assert result["metadata"]["aep_compression_ratio"] == 0.5
        assert result["metadata"]["aep_compression_tokens_saved"] == 1500


@pytest.mark.asyncio
class TestPhase08E2EFallbackHandling:
    """Tests for graceful degradation when services unavailable."""

    async def test_router_timeout_fallback_to_tier_frontier(self):
        """RouteLLM timeout falls back to tier-high without crashing.

        Expected:
        - No ae_routed_model set (timeout = skip routing)
        - Call proceeds unmodified
        - No exception raised
        """
        from gateway.routers.route_quality_gate import AEPRouterLogger

        router = AEPRouterLogger()

        data = {
            "messages": [{"role": "user", "content": "test"}],
            "litellm_params": {},
        }

        # Mock timeout
        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            import httpx
            mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            # Should not raise, should return unmodified data
            result = await router.async_pre_call_hook(None, None, data, "completion")

        # Routing metadata should not be added on timeout
        assert "ae_routed_model" not in result.get("litellm_params", {})
        assert result["messages"] == data["messages"]

    async def test_router_connection_error_fallback(self):
        """RouteLLM connection error falls back gracefully.

        Expected:
        - No ae_routed_model set
        - Call proceeds unmodified
        """
        from gateway.routers.route_quality_gate import AEPRouterLogger

        router = AEPRouterLogger()

        data = {
            "messages": [{"role": "user", "content": "test"}],
            "litellm_params": {},
        }

        # Mock connection error
        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            import httpx
            mock_client.post = AsyncMock(side_effect=httpx.ConnectError("connection failed"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await router.async_pre_call_hook(None, None, data, "completion")

        # Should return unmodified data
        assert "ae_routed_model" not in result.get("litellm_params", {})
        assert result == data

    async def test_compressor_timeout_fallback_uncompressed(self):
        """Compressor timeout falls back to uncompressed message.

        Expected:
        - Original message preserved
        - No compression metadata added
        - Call proceeds
        """
        from gateway.callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 300}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock compressor timeout
        with patch("gateway.callbacks.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            import httpx
            mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Should return uncompressed data
        assert result["messages"][-1]["content"] == "test prompt " * 300
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_both_services_unavailable_call_proceeds(self):
        """Both router and compressor unavailable: call still proceeds.

        Expected:
        - Data passes through both hooks unmodified
        - No exceptions raised
        """
        from routers.route_quality_gate import AEPRouterLogger
        from callbacks import AEPCompressionLogger

        router = AEPRouterLogger()
        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test"}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        # Mock both to fail
        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_router_class, \
             patch("callbacks.httpx.AsyncClient") as mock_compressor_class:

            import httpx

            # Router fails
            mock_router_client = AsyncMock()
            mock_router_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            mock_router_client.__aenter__ = AsyncMock(return_value=mock_router_client)
            mock_router_client.__aexit__ = AsyncMock(return_value=None)
            mock_router_class.return_value = mock_router_client

            # Compressor fails
            mock_compressor_client = AsyncMock()
            mock_compressor_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            mock_compressor_client.__aenter__ = AsyncMock(return_value=mock_compressor_client)
            mock_compressor_client.__aexit__ = AsyncMock(return_value=None)
            mock_compressor_class.return_value = mock_compressor_client

            # Both should pass through without raising
            result = await router.async_pre_call_hook(None, None, data, "completion")
            result = await compressor.async_pre_call_hook(None, None, result, "completion")

        # Data should be unchanged
        assert result["messages"] == data["messages"]
        assert "ae_routed_model" not in result["litellm_params"]
        assert "aep_compression_ratio" not in result["litellm_params"]


@pytest.mark.asyncio
class TestPhase08E2ECompressionEvalGate:
    """Tests eval gate requirements for compression."""

    async def test_compression_skipped_when_eval_not_cleared(self):
        """Compression not applied when eval_cleared is False.

        Expected:
        - aep_eval_cleared=False blocks compression
        - Original message preserved
        """
        from gateway.callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 500}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": False,  # NOT cleared
            },
        }

        result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Should not compress when eval not cleared
        assert result["messages"][-1]["content"] == "test prompt " * 500
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_compression_skipped_when_not_enabled(self):
        """Compression not applied when disabled flag set.

        Expected:
        - aep_compress_enabled=False skips hook entirely
        """
        from gateway.callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()

        data = {
            "messages": [{"role": "user", "content": "test " * 500}],
            "litellm_params": {
                "aep_compress_enabled": False,  # Disabled
                "aep_eval_cleared": True,
            },
        }

        result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Should not compress when disabled
        assert result == data
