"""B9: iteration runaway guardrail — uses the real task id, atomic increment,
and configurable fail mode.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

try:
    from litellm.exceptions import PermissionDeniedError as _PermissionDeniedError
except ImportError:  # pragma: no cover
    class _PermissionDeniedError(Exception):
        def __init__(self, message="", **_):
            super().__init__(message)


def _data(max_iter=3, task_id="task-1", with_task=True):
    md = {"tags": {}}
    if with_task:
        md["ae_task_id"] = task_id
    return {
        "litellm_params": {"aep_max_iterations": max_iter},
        "metadata": md,
        "messages": [{"role": "user", "content": "hi"}],
        "model": "tier-mid",
    }


def _cache(incr_return=None, incr_exc=None):
    c = MagicMock()
    c.async_increment_cache = (
        AsyncMock(side_effect=incr_exc) if incr_exc is not None else AsyncMock(return_value=incr_return)
    )
    c.async_get_cache = AsyncMock(return_value=0)
    c.async_set_cache = AsyncMock()
    return c


@pytest.mark.asyncio
async def test_blocks_when_over_cap_using_real_task_id():
    from callbacks import AEPCompressionLogger
    cache = _cache(incr_return=4)
    with pytest.raises(_PermissionDeniedError):
        await AEPCompressionLogger().async_pre_call_hook(
            user_api_key_dict=MagicMock(), cache=cache, data=_data(max_iter=3), call_type="completion"
        )
    # counted under the real task id, not "unknown"
    cache.async_increment_cache.assert_awaited_with("aep:iter:task-1", 1)


@pytest.mark.asyncio
async def test_allows_within_cap():
    from callbacks import AEPCompressionLogger
    out = await AEPCompressionLogger().async_pre_call_hook(
        user_api_key_dict=MagicMock(), cache=_cache(incr_return=2), data=_data(max_iter=3), call_type="completion"
    )
    assert isinstance(out, dict)


@pytest.mark.asyncio
async def test_skips_when_no_task_id():
    from callbacks import AEPCompressionLogger
    cache = _cache(incr_return=99)
    out = await AEPCompressionLogger().async_pre_call_hook(
        user_api_key_dict=MagicMock(), cache=cache, data=_data(max_iter=3, with_task=False), call_type="completion"
    )
    assert isinstance(out, dict)
    cache.async_increment_cache.assert_not_awaited()


@pytest.mark.asyncio
async def test_fail_closed_blocks_on_cache_error(monkeypatch):
    import callbacks
    monkeypatch.setattr(callbacks, "_GUARDRAIL_FAIL_CLOSED", True)
    cache = _cache(incr_exc=RuntimeError("counter store down"))
    with pytest.raises(_PermissionDeniedError):
        await callbacks.AEPCompressionLogger().async_pre_call_hook(
            user_api_key_dict=MagicMock(), cache=cache, data=_data(max_iter=3), call_type="completion"
        )
