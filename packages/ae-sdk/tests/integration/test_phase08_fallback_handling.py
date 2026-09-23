"""Integration tests for fallback handling in Phase 08.

Tests graceful degradation when RouteLLM, compression service, or both are unavailable.
Verifies that failures in optimization services do NOT cause the main call to fail.
"""
from __future__ import annotations

import sys
import os
from unittest.mock import AsyncMock, MagicMock, patch

# Add paths for imports (repo_root/services/gateway from packages/ae-sdk/tests/integration/)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../../../services/gateway'))

import pytest
import httpx


@pytest.mark.asyncio
class TestFallbackHandlingRouter:
    """Fallback handling for RouteLLM service."""

    async def test_router_service_down_returns_unmodified_data(self):
        """When RouteLLM service is down, routing is skipped gracefully."""
        from routers.route_quality_gate import AEPRouterLogger

        router = AEPRouterLogger()
        data = {
            "messages": [{"role": "user", "content": "What is AI?"}],
            "model": "gpt-5.6-terra",
            "litellm_params": {},
        }

        # Simulate service completely unavailable
        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(side_effect=httpx.ConnectError("Connection refused"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await router.async_pre_call_hook(None, None, data, "completion")

        # Data passes through unmodified
        assert result == data
        assert "ae_routed_model" not in result["litellm_params"]

    async def test_router_malformed_response_fallback(self):
        """When RouteLLM returns invalid JSON, fallback gracefully."""
        from gateway.routers.route_quality_gate import AEPRouterLogger

        router = AEPRouterLogger()
        data = {
            "messages": [{"role": "user", "content": "test"}],
            "litellm_params": {},
        }

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_response = AsyncMock()
            mock_response.json = AsyncMock(side_effect=ValueError("Invalid JSON"))
            mock_response.raise_for_status = AsyncMock()

            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await router.async_pre_call_hook(None, None, data, "completion")

        # Should gracefully skip routing on parse error
        assert result == data
        assert "ae_routed_model" not in result["litellm_params"]

    async def test_router_http_error_fallback(self):
        """When RouteLLM returns HTTP error, fallback gracefully."""
        from gateway.routers.route_quality_gate import AEPRouterLogger

        router = AEPRouterLogger()
        data = {
            "messages": [{"role": "user", "content": "test"}],
            "litellm_params": {},
        }

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_response = AsyncMock()
            mock_response.raise_for_status = AsyncMock(
                side_effect=httpx.HTTPStatusError("500 Server Error", request=MagicMock(), response=MagicMock())
            )

            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await router.async_pre_call_hook(None, None, data, "completion")

        # Should return unmodified data on HTTP error
        assert result == data
        assert "ae_routed_model" not in result["litellm_params"]

    async def test_router_timeout_does_not_block_litellm_call(self):
        """Router timeout should NOT cause LiteLLM to timeout.

        Expected:
        - Router timeout causes routing to be skipped
        - Message is passed through unmodified
        - LiteLLM can proceed with original request
        """
        from gateway.routers.route_quality_gate import AEPRouterLogger

        router = AEPRouterLogger()
        data = {
            "messages": [{"role": "user", "content": "Complete this text: " * 100}],
            "model": "gpt-5.6-terra",
            "litellm_params": {},
        }

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            # Simulate timeout that would delay the call
            mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("Timeout"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await router.async_pre_call_hook(None, None, data, "completion")

        # Call should proceed without modification
        assert result["messages"] == data["messages"]
        assert result["model"] == data["model"]
        assert "ae_routed_model" not in result["litellm_params"]


@pytest.mark.asyncio
class TestFallbackHandlingCompression:
    """Fallback handling for compression service."""

    async def test_compression_service_down_returns_uncompressed(self):
        """When compression service is down, calls proceed uncompressed."""
        from callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()
        compressor.cache = None

        long_text = "This is a test prompt. " * 500

        data = {
            "messages": [{"role": "user", "content": long_text}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        with patch("callbacks.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(side_effect=httpx.ConnectError("Connection refused"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Message should be uncompressed
        assert result["messages"][-1]["content"] == long_text
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_compression_malformed_response_fallback(self):
        """When compression returns invalid JSON, fallback to uncompressed."""
        from callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 300}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        with patch("callbacks.httpx.AsyncClient") as mock_client_class:
            mock_response = AsyncMock()
            mock_response.json = AsyncMock(side_effect=ValueError("Invalid JSON"))
            mock_response.raise_for_status = AsyncMock()

            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Should return uncompressed on parse error
        assert result["messages"][-1]["content"] == "test prompt " * 300
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_compression_missing_required_fields_fallback(self):
        """When compressor response lacks required fields, fallback gracefully."""
        from callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test prompt " * 300}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        with patch("callbacks.httpx.AsyncClient") as mock_client_class:
            mock_response = AsyncMock()
            # Response missing compressed_text field
            mock_response.json = AsyncMock(return_value={
                "original_tokens": 3000,
                # Missing: compressed_text, compressed_tokens, ratio_achieved
            })
            mock_response.raise_for_status = AsyncMock()

            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Should gracefully skip compression on incomplete response
        assert result["messages"][-1]["content"] == "test prompt " * 300
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_compression_http_error_fallback(self):
        """When compression returns HTTP error, fallback to uncompressed."""
        from callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test " * 300}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        with patch("callbacks.httpx.AsyncClient") as mock_client_class:
            mock_response = AsyncMock()
            mock_response.raise_for_status = AsyncMock(
                side_effect=httpx.HTTPStatusError("500 Server Error", request=MagicMock(), response=MagicMock())
            )

            mock_client = AsyncMock()
            mock_client.post = AsyncMock(return_value=mock_response)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Should return uncompressed on HTTP error
        assert result["messages"][-1]["content"] == "test " * 300
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_compression_timeout_does_not_block_call(self):
        """Compression timeout should NOT block the LiteLLM call.

        Expected:
        - Compression timeout causes compression to be skipped
        - Call proceeds with original message
        """
        from callbacks import AEPCompressionLogger

        compressor = AEPCompressionLogger()
        compressor.cache = None

        long_text = "This is a test prompt. " * 500

        data = {
            "messages": [{"role": "user", "content": long_text}],
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        with patch("callbacks.httpx.AsyncClient") as mock_client_class:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("Timeout"))
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_class.return_value = mock_client

            result = await compressor.async_pre_call_hook(None, None, data, "completion")

        # Call should proceed with original text
        assert result["messages"][-1]["content"] == long_text
        assert "aep_compression_ratio" not in result["litellm_params"]


@pytest.mark.asyncio
class TestFallbackHandlingBothServices:
    """Fallback handling when both router and compressor are unavailable."""

    async def test_both_services_down_call_proceeds_normally(self):
        """When both services are down, call still proceeds normally.

        This is the critical test for graceful degradation:
        - Router down: skip routing
        - Compression down: skip compression
        - Final call: proceeds with original message and model
        """
        from gateway.routers.route_quality_gate import AEPRouterLogger
        from callbacks import AEPCompressionLogger

        router = AEPRouterLogger()
        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test message " * 300}],
            "model": "gpt-5.6-terra",
            "litellm_params": {
                "aep_compress_enabled": True,
                "aep_eval_cleared": True,
            },
        }

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_router_class, \
             patch("callbacks.httpx.AsyncClient") as mock_compressor_class:

            # Both fail
            mock_router_client = AsyncMock()
            mock_router_client.post = AsyncMock(side_effect=httpx.ConnectError("down"))
            mock_router_client.__aenter__ = AsyncMock(return_value=mock_router_client)
            mock_router_client.__aexit__ = AsyncMock(return_value=None)
            mock_router_class.return_value = mock_router_client

            mock_compressor_client = AsyncMock()
            mock_compressor_client.post = AsyncMock(side_effect=httpx.ConnectError("down"))
            mock_compressor_client.__aenter__ = AsyncMock(return_value=mock_compressor_client)
            mock_compressor_client.__aexit__ = AsyncMock(return_value=None)
            mock_compressor_class.return_value = mock_compressor_client

            # Chain through both hooks
            result = await router.async_pre_call_hook(None, None, data, "completion")
            result = await compressor.async_pre_call_hook(None, None, result, "completion")

        # Data should be completely unchanged
        assert result["messages"] == data["messages"]
        assert result["model"] == data["model"]
        assert "ae_routed_model" not in result["litellm_params"]
        assert "aep_compression_ratio" not in result["litellm_params"]

    async def test_sequential_failures_accumulate_gracefully(self):
        """Multiple sequential failures should not cascade or compound."""
        from gateway.routers.route_quality_gate import AEPRouterLogger
        from callbacks import AEPCompressionLogger

        router = AEPRouterLogger()
        compressor = AEPCompressionLogger()
        compressor.cache = None

        data = {
            "messages": [{"role": "user", "content": "test " * 400}],
            "model": "gpt-5.6-terra",
            "litellm_params": {},
        }

        with patch("routers.route_quality_gate.httpx.AsyncClient") as mock_router_class, \
             patch("callbacks.httpx.AsyncClient") as mock_compressor_class:

            # Router returns timeout
            mock_router_client = AsyncMock()
            mock_router_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
            mock_router_client.__aenter__ = AsyncMock(return_value=mock_router_client)
            mock_router_client.__aexit__ = AsyncMock(return_value=None)
            mock_router_class.return_value = mock_router_client

            # Compressor returns 500 error
            mock_compressor_response = AsyncMock()
            mock_compressor_response.raise_for_status = AsyncMock(
                side_effect=httpx.HTTPStatusError("500", request=MagicMock(), response=MagicMock())
            )

            mock_compressor_client = AsyncMock()
            mock_compressor_client.post = AsyncMock(return_value=mock_compressor_response)
            mock_compressor_client.__aenter__ = AsyncMock(return_value=mock_compressor_client)
            mock_compressor_client.__aexit__ = AsyncMock(return_value=None)
            mock_compressor_class.return_value = mock_compressor_client

            # First failure: timeout
            result = await router.async_pre_call_hook(None, None, data, "completion")
            # Second failure: HTTP error
            result = await compressor.async_pre_call_hook(None, None, result, "completion")

        # Despite multiple failures, data is clean and consistent
        assert result["messages"] == data["messages"]
        assert "ae_routed_model" not in result["litellm_params"]
        assert "aep_compression_ratio" not in result["litellm_params"]
