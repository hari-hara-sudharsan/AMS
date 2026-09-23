"""ae.instrument() — auto-instrument an OpenAI-compatible client (SDK-04).

Wraps chat.completions.create so every call made inside an ae.task() boundary
gets the six-tag metadata injected, the system prompt captured, and guardrails
enforced — with no per-call extra_body and no private imports in user code.

The wrapper treats `model` as an opaque string, so Gemini / Claude / GPT all
route through the LiteLLM proxy unchanged (D-06). It returns the SAME client
object (mutated in place) so typing and isinstance checks are unaffected.
"""

from __future__ import annotations

import functools
import inspect
import warnings
from typing import Any, TypeVar

from ae._baggage import build_metadata
from ae._config import get_config
from ae._context import _CURRENT_TASK
from ae._guardrail import check_guardrail
from ae._tool import _on_attempt

ClientT = TypeVar("ClientT")


def _global_tags(config: Any) -> dict[str, Any]:
    """Assemble the project/environment/team dict from the stored AEPConfig."""
    return {
        "project": config.project,
        "environment": config.env,
        "team": config.default_tags.get("team", "default"),
    }


def _prepare(kwargs: dict[str, Any], ctx: Any) -> None:
    """Inject metadata + run the guardrail for the given task context. Mutates kwargs.

    No-op when ctx is None (preserves the Rung-0 gateway fallback).
    Increments ctx.iterations and runs check_guardrail BEFORE building metadata,
    so an aborting breach raises before the LLM call runs.
    If build_metadata raises, ctx.iterations is rolled back so accounting stays
    consistent for tasks that catch and retry.
    """
    if ctx is None:
        return
    config = get_config()
    if config is None:
        return

    # Agent retry-loop detection: if the previous step (tool or LLM call) failed,
    # this call is the self-correcting re-attempt — count it as a retry BEFORE
    # building metadata so the ae.retries stamp on this very call includes it.
    was_retry = ctx.pending_failure
    _on_attempt(ctx)
    ctx.iterations += 1
    warning = check_guardrail(ctx, config.guardrail)
    if warning:
        warnings.warn(warning, UserWarning, stacklevel=3)

    try:
        meta = build_metadata(
            ctx,
            _global_tags(config),
            messages=kwargs.get("messages"),
            model=kwargs.get("model"),
        )
    except Exception:
        ctx.iterations -= 1  # roll back: this call never went out
        if was_retry:
            ctx.retries -= 1
            ctx.pending_failure = True
        raise
    extra_body = kwargs.setdefault("extra_body", {})
    caller_meta = extra_body.get("metadata")
    if caller_meta is None:
        extra_body["metadata"] = meta
    else:
        for key, value in meta.items():
            caller_meta.setdefault(key, value)  # caller wins


def _account(ctx: Any, response: Any) -> None:
    """Best-effort accumulate response cost onto the task context."""
    if ctx is None or response is None:
        return
    hidden = getattr(response, "_hidden_params", None)
    if isinstance(hidden, dict):
        cost = hidden.get("response_cost")
        if cost:
            ctx.cost_usd += float(cost)


def _record_llm_failure(ctx: Any) -> None:
    """Record a failed LLM call (exception surfaced from the client) so the
    next attempt counts as a retry. Never swallows — caller re-raises."""
    if ctx is not None:
        ctx.failed_llm_calls += 1
        ctx.pending_failure = True


def instrument(client: ClientT) -> ClientT:
    """Wrap an OpenAI-compatible client so every chat.completions.create call
    auto-injects AEP six-tag metadata, captures the system prompt, and enforces
    guardrails from the active ae.task() context.

    Returns the SAME client object (mutated in place). Supports both OpenAI
    (sync) and AsyncOpenAI (async) clients.

    Raises:
        RuntimeError: if ae.init() has not been called yet.
    """
    config = get_config()
    if config is None:
        raise RuntimeError("ae.init() must be called before ae.instrument()")

    completions = client.chat.completions
    original = completions.create

    if getattr(original, "__ae_instrumented__", False):
        return client

    if inspect.iscoroutinefunction(original):
        @functools.wraps(original)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = _CURRENT_TASK.get()
            _prepare(kwargs, ctx)
            try:
                response = await original(*args, **kwargs)
            except Exception:
                _record_llm_failure(ctx)
                raise
            _account(ctx, response)
            return response
    else:
        @functools.wraps(original)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            ctx = _CURRENT_TASK.get()
            _prepare(kwargs, ctx)
            try:
                response = original(*args, **kwargs)
            except Exception:
                _record_llm_failure(ctx)
                raise
            _account(ctx, response)
            return response

    wrapper.__ae_instrumented__ = True  # type: ignore[attr-defined]
    completions.create = wrapper  # type: ignore[assignment]
    return client
