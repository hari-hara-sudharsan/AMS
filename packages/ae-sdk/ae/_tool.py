"""ae.tool — mark agent tool functions for retry-loop detection (SDK).

An *agent retry loop* is an error-handling mechanism where an autonomous agent
re-executes a failed step or tool call: it reads the error, self-corrects its
inputs, and tries again until a success or stop condition. ``@ae.tool`` gives
the SDK visibility into the failure half of that loop.

Failure detection (three channels, all local — no network calls, hot-path safe):
  1. **Exceptions** — the tool raises; counted and re-raised unchanged.
  2. **MCP tool-execution errors** — per the Model Context Protocol spec
     (2025-11-25, SEP-1303), tools SHOULD return errors as results with
     ``isError: true`` instead of raising, precisely so models can self-correct
     and retry. The wrapper auto-detects that standardized flag on returned
     dicts and objects.
  3. **Custom conventions** — ``@ae.tool(failure_when=predicate)`` marks the
     result a failure when ``predicate(result)`` is truthy (for non-MCP error
     shapes like ``{"error": ...}`` or ``status >= 400``).

On failure: ``ctx.tool_failures`` is incremented and ``ctx.pending_failure`` is
set on the active :class:`TaskContext`. The next attempt (an LLM call via
``ae.instrument``/``ae.adk``, or another decorated tool call) consumes the flag
and increments ``ctx.retries``. ``ae.retries`` is stamped into request metadata
by ``_baggage.build_metadata``.

Repeated-tool-call loop signal: consecutive invocations of the SAME tool inside
one task indicate a stuck/repeat loop even without explicit errors. The wrapper
tracks a hash of the tool identity in memory (never emitted) and counts
same-as-previous transitions in ``ctx.tool_repeats`` (stamped as
``ae.tool_repeats`` when > 0). No tool names, arguments, or results are
recorded — only counters attributed to project/feature/agent via the existing
six-tag contract.

Usage — all forms are supported::

    @ae.tool
    async def search_flights(origin, destination): ...

    @ae.tool()
    def check_policy(booking): ...

    @ae.tool(failure_when=lambda r: isinstance(r, dict) and "error" in r)
    async def fetch_rates(currency): ...

The decorator is a no-op outside an ``ae.task()`` boundary and always re-raises
tool exceptions (never swallows) and returns results unchanged.
"""

from __future__ import annotations

import functools
import hashlib
import inspect
from typing import Any, Callable, TypeVar, overload

from ae._context import TaskContext, _CURRENT_TASK

F = TypeVar("F", bound=Callable[..., Any])


def _on_attempt(ctx: TaskContext | None) -> None:
    """Consume a pending failure: this attempt is a retry (failure → re-execution)."""
    if ctx is not None and ctx.pending_failure:
        ctx.retries += 1
        ctx.pending_failure = False


def _on_failure(ctx: TaskContext | None) -> None:
    """Record a tool failure; the next attempt will count as a retry."""
    if ctx is not None:
        ctx.tool_failures += 1
        ctx.pending_failure = True


def _track_repeat(ctx: TaskContext | None, tool_hash: str) -> None:
    """Count consecutive same-tool invocations (stuck-loop signal).

    Only the hash is compared/stored — tool identity never leaves the process.
    """
    if ctx is None:
        return
    ctx.tool_calls += 1
    if ctx._last_tool_hash == tool_hash:
        ctx.tool_repeats += 1
    ctx._last_tool_hash = tool_hash


def _is_mcp_error(result: Any) -> bool:
    """Detect the MCP CallToolResult error flag (spec 2025-11-25 / SEP-1303).

    MCP tool-execution errors are returned as normal results carrying
    ``isError: true`` — no exception is raised — so models can read the error
    and self-correct. Handles both dict-shaped results and typed objects
    (e.g. ``mcp.types.CallToolResult``).
    """
    if isinstance(result, dict):
        return bool(result.get("isError", False))
    return bool(getattr(result, "isError", False) or getattr(result, "is_error", False))


def _check_result(
    ctx: TaskContext | None,
    result: Any,
    failure_when: Callable[[Any], bool] | None,
) -> None:
    """Classify a returned (non-raising) result as success or soft failure."""
    try:
        failed = _is_mcp_error(result) or (failure_when is not None and bool(failure_when(result)))
    except Exception:
        # A broken predicate must never break the tool call itself.
        failed = False
    if failed:
        _on_failure(ctx)


@overload
def tool(fn: F) -> F: ...
@overload
def tool(*, failure_when: Callable[[Any], bool] | None = None) -> Callable[[F], F]: ...


def tool(
    fn: F | None = None,
    *,
    failure_when: Callable[[Any], bool] | None = None,
) -> Any:
    """Decorate an agent tool so failures feed retry-loop detection.

    Supports sync and async functions, and ``@ae.tool``, ``@ae.tool()``, and
    ``@ae.tool(failure_when=...)`` forms. Exceptions always propagate unchanged
    and results are returned unmodified — this decorator only counts.

    Args:
        fn: The tool function (bare-decorator form).
        failure_when: Optional predicate evaluated on the tool's return value;
            truthy → the result counts as a soft failure. MCP ``isError`` results
            are detected automatically regardless of this predicate.
    """
    if fn is None:
        return functools.partial(tool, failure_when=failure_when)

    if getattr(fn, "__ae_tool__", False):
        return fn

    tool_hash = hashlib.sha256(
        f"{getattr(fn, '__module__', '')}.{getattr(fn, '__qualname__', repr(fn))}".encode()
    ).hexdigest()[:16]

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = _CURRENT_TASK.get()
            _on_attempt(ctx)
            _track_repeat(ctx, tool_hash)
            try:
                result = await fn(*args, **kwargs)
            except Exception:
                _on_failure(ctx)
                raise
            _check_result(ctx, result, failure_when)
            return result
    else:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = _CURRENT_TASK.get()
            _on_attempt(ctx)
            _track_repeat(ctx, tool_hash)
            try:
                result = fn(*args, **kwargs)
            except Exception:
                _on_failure(ctx)
                raise
            _check_result(ctx, result, failure_when)
            return result

    wrapper.__ae_tool__ = True  # type: ignore[attr-defined]
    return wrapper
