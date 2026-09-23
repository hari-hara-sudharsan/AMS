"""ae.adk — instrument a Google ADK ``LiteLlm`` model (SDK-04 for ADK).

Google ADK's ``LiteLlm.generate_content_async()`` funnels BOTH streaming and
non-streaming requests through a single seam::

    await self.llm_client.acompletion(**completion_args)

We wrap that one method and reuse the exact same injection brain the OpenAI
path uses (``ae._instrument._prepare`` / ``_account``). So an ADK agent gets the
six AEP tags, system-prompt capture, guardrail enforcement, and cost accounting
with no per-call code — identical semantics to ``ae.instrument()``.

Because the ``model`` string and ``api_base`` are opaque to us, this works
whether the model points at the LiteLLM proxy (recommended — the proxy owns the
Langfuse callback) or a provider directly.

Usage (agent-side)::

    import os
    import ae
    import ae.adk
    from google.adk.models.lite_llm import LiteLlm

    ae.init(project="vehicle-diagnostics-demo", env="dev", api_key="sk-aep-...")

    model = ae.adk.instrument_model(LiteLlm(
        model="openai/tier-auto",
        api_base=os.environ["LITELLM_URL"],
        api_key=os.environ["LITELLM_MASTER_KEY"],
    ))
    # ... pass `model` to every LlmAgent; wrap runner.run_async in ae.task() ...

This module imports nothing from google-adk (it duck-types the ``.llm_client``
seam), so importing ``ae`` never requires google-adk to be installed.

For **per-sub-agent** tagging (each sub-agent its own trace/feature) see
``ae.adk.agent_task()`` below — it installs ADK callbacks that stamp a distinct
task identity per agent right before the same seam.
"""

from __future__ import annotations

import functools
from typing import Any, TypeVar

from uuid6 import uuid7

from ae._context import TaskContext, _CURRENT_TASK
from ae._exceptions import AEPMissingTagError
from ae._instrument import _account, _prepare, _record_llm_failure
from ae._registration import register_agent

ModelT = TypeVar("ModelT")


def instrument_model(model: ModelT) -> ModelT:
    """Wrap an ADK ``LiteLlm`` so every call inside an ``ae.task()`` boundary
    auto-injects AEP six-tag metadata, captures the system prompt, enforces
    guardrails, and accrues cost — reusing the same brain as ``ae.instrument()``.

    Returns the SAME model object (mutated in place). Idempotent: calling twice
    is a no-op.

    Args:
        model: A ``google.adk.models.lite_llm.LiteLlm`` instance (duck-typed:
            any object exposing ``.llm_client.acompletion``).

    Returns:
        The same model, with its ``llm_client.acompletion`` wrapped.

    Raises:
        TypeError: if ``model`` does not expose a ``.llm_client.acompletion``
            seam (e.g. a non-LiteLlm ADK model or an incompatible ADK version).
    """
    client = getattr(model, "llm_client", None)
    original = getattr(client, "acompletion", None)
    if client is None or original is None:
        raise TypeError(
            "ae.adk.instrument_model expects a LiteLlm-style model exposing "
            f"`.llm_client.acompletion`; got {type(model).__name__}. "
            "Only ADK LiteLlm models are supported."
        )

    if getattr(original, "__ae_instrumented__", False):
        return model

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

    wrapper.__ae_instrumented__ = True  # type: ignore[attr-defined]
    client.acompletion = wrapper  # type: ignore[assignment]
    return model


def agent_task(
    feature: str,
    usecase: str,
    agent: str,
    user_segment: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """Give a single ADK ``LlmAgent`` its own AEP task identity.

    Returns a dict of ADK callback kwargs to spread into an ``LlmAgent(...)``::

        from google.adk.agents import LlmAgent

        diagnostic_agent = LlmAgent(
            name="diagnostic_agent",
            model=advisor_model,                       # ae.adk.instrument_model(...)
            instruction=...,
            tools=[...],
            **ae.adk.agent_task(
                feature="fault-diagnosis",
                usecase="dtc-lookup",
                agent="diagnostic-agent",
            ),
        )

    Why this exists
    ---------------
    In a raw-OpenAI app *your* Python code opens an ``ae.task()`` boundary around
    each call, so each logical agent already gets its own ``task_id`` (hence its
    own Langfuse trace and its own single-feature trace tags). In an ADK app the
    LLM decides *at runtime* which sub-agent to call inside ``run_async()`` — those
    call sites don't exist in your source, so there's nowhere to put an
    ``async with ae.task(...)``. This helper pre-declares each agent's identity and
    installs a ``before_model_callback`` that stamps it onto the ContextVar
    immediately before ADK's ``generate_content_async`` seam runs (both execute in
    the *same* coroutine/context — no isolation — so the stamp is visible to the
    instrumented ``acompletion``). The result: **one agent == one task_id == one
    trace == one feature**, matching the raw-OpenAI convention and keeping the
    Action-Item Engine's per-feature scoping correct.

    Use together with :func:`instrument_model` (which wraps the shared model's
    ``acompletion`` seam). This helper controls *what* task identity is current
    when that seam fires; ``instrument_model`` does the actual tag injection.

    A fresh ``task_id`` (uuid7) is minted once per ``(agent, invocation)`` and
    reused across every LLM call that agent makes within one ADK invocation, so
    ``ae.iterations`` counts that agent's calls correctly. The ``after_agent_callback``
    drops the per-invocation entry to bound memory.

    Note:
        Each agent should be given a **distinct** ``feature``/``usecase`` — sharing
        a feature across sub-agents re-merges them for feature-scoped analytics.

    Args:
        feature: ae.feature tag for this agent (mandatory, non-empty).
        usecase: ae.usecase tag for this agent (mandatory, non-empty).
        agent: ae.agent_name tag for this agent (mandatory, non-empty).
        user_segment: Optional ae.user_segment cohort tag.
        session_id: Optional network-run grouping ID shared across agents.
            Defaults to the ADK ``invocation_id`` — every sub-agent in one
            ``run_async()`` invocation already shares it, so a whole network
            run aggregates as ONE session in economics automatically while
            each agent keeps its own task_id/trace.

    Returns:
        ``{"before_model_callback": ..., "after_agent_callback": ...}`` — spread
        into the ``LlmAgent(...)`` constructor.

    Raises:
        AEPMissingTagError: if any of feature/usecase/agent is empty.
    """
    missing = [
        name
        for name, val in (("feature", feature), ("usecase", usecase), ("agent", agent))
        if not val or not val.strip()
    ]
    if missing:
        raise AEPMissingTagError(missing)

    # Per-invocation cache: one TaskContext per ADK invocation for THIS agent.
    # The closure is already per-agent (each agent_task() call has its own cache),
    # so keying by invocation_id alone isolates concurrent invocations while
    # keeping a stable task_id across an agent's multiple LLM calls in one run.
    _cache: dict[str, TaskContext] = {}

    def _before_model_callback(callback_context: Any, llm_request: Any = None) -> None:
        invocation_id = getattr(callback_context, "invocation_id", "") or ""
        ctx = _cache.get(invocation_id)
        if ctx is None:
            ctx = TaskContext(
                task_id=str(uuid7()),
                feature=feature,
                usecase=usecase,
                agent_name=agent,
                user_segment=user_segment,
                # Shared network-run ID: explicit session_id wins; otherwise the
                # ADK invocation_id (identical for every sub-agent in one
                # run_async() invocation) groups the whole network run as one
                # economics session with zero user code.
                session_id=session_id or invocation_id,
            )
            _cache[invocation_id] = ctx
            register_agent(feature, agent)
        # Same context as the acompletion seam (no ADK copy_context on this path),
        # so this set is visible to instrument_model's wrapper. No token/reset:
        # every call re-stamps its own agent, last-writer-wins, self-restoring
        # when control returns to a parent agent's next model call.
        _CURRENT_TASK.set(ctx)
        return None

    def _after_agent_callback(callback_context: Any) -> None:
        invocation_id = getattr(callback_context, "invocation_id", "") or ""
        _cache.pop(invocation_id, None)
        return None

    return {
        "before_model_callback": _before_model_callback,
        "after_agent_callback": _after_agent_callback,
    }
