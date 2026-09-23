"""Task decorator and async context manager for AEP task boundaries.

Implements SDK-02 (decorator) and SDK-03 (async context manager).

Design: `task` is a single class that serves as both decorator and
async context manager. This avoids duplicating context lifecycle code.

Context propagation uses Python contextvars.ContextVar (_CURRENT_TASK):
- asyncio.create_task() copies the current context snapshot (PEP 567)
- asyncio.to_thread() inherits context automatically (Python 3.9+)
- threading.local would drop context across await boundaries — NOT used

Per D-08: check_guardrail() is exposed for use by LLM call wrappers.
It is NOT called automatically inside __aenter__ — the task boundary
opens the context, but guardrail checks happen at each LLM call site.
"""

from __future__ import annotations

import contextvars
import warnings
from functools import wraps
from typing import Any

from uuid6 import uuid7

from ae._context import TaskContext, _CURRENT_TASK
from ae._config import get_config
from ae._exceptions import AEPMissingTagError
from ae._guardrail import check_guardrail
from ae._registration import register_agent


class task:
    """Dual-use: decorator (@ae.task) and async context manager (async with ae.task()).

    Usage as decorator (SDK-02):
        @ae.task(feature="search", usecase="query", agent="retriever")
        async def search_documents(query: str) -> list[str]:
            ...

    Usage as context manager (SDK-03):
        async with ae.task(feature="chat", usecase="completion", agent="chatbot") as t:
            response = await client.chat.completions.create(...)
            t.tag(user_segment="premium")

    Multi-agent networks: pass a shared ``session_id`` to every agent's task so
    economics can aggregate the whole network run as one session while each
    agent keeps its own task_id/trace:

        run_id = str(uuid7())
        async with ae.task(feature="diagnosis", ..., session_id=run_id): ...
        async with ae.task(feature="triage", ..., session_id=run_id): ...

    The returned TaskContext (t) provides:
        - t.task_id     — uuid7 identifier; set as Langfuse trace_id
        - t.tag(**kw)   — update extra_tags for late-bound metadata (SDK-06)
        - t.iterations  — incremented by SDK wrappers on each LLM call
        - t.cost_usd    — accumulated from LLM response callbacks
    """

    def __init__(
        self,
        feature: str,
        usecase: str,
        agent: str,
        guardrail: Any = None,
        user_segment: str = "",
        session_id: str = "",
    ):
        missing = [name for name, val in (("feature", feature), ("usecase", usecase), ("agent", agent)) if not val or not val.strip()]
        if missing:
            raise AEPMissingTagError(missing)
        self.feature = feature
        self.usecase = usecase
        self.agent = agent
        # Optional end-user cohort (ae.user_segment) — not mandatory.
        self.user_segment = user_segment or ""
        # Optional network-run grouping ID — not mandatory. Empty means the
        # task is its own session (build_metadata falls back to task_id).
        self.session_id = session_id or ""
        self._guardrail_override = guardrail
        self._token: contextvars.Token | None = None

    def __call__(self, fn):
        """Use as decorator: @ae.task(feature=..., usecase=..., agent=..., user_segment=...)"""
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            async with self.__class__(
                feature=self.feature,
                usecase=self.usecase,
                agent=self.agent,
                guardrail=self._guardrail_override,
                user_segment=self.user_segment,
                session_id=self.session_id,
            ):
                return await fn(*args, **kwargs)
        return wrapper

    async def __aenter__(self) -> TaskContext:
        """Open a task boundary. Creates TaskContext and sets _CURRENT_TASK."""
        ctx = TaskContext(
            task_id=str(uuid7()),
            feature=self.feature,
            usecase=self.usecase,
            agent_name=self.agent,
            user_segment=self.user_segment,
            session_id=self.session_id,
        )
        self._token = _CURRENT_TASK.set(ctx)
        register_agent(self.feature, self.agent)
        return ctx

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> bool:
        """Close the task boundary. Resets _CURRENT_TASK to prior value."""
        if self._token is not None:
            _CURRENT_TASK.reset(self._token)
            self._token = None
        # Do not suppress exceptions
        return False


def _get_active_context() -> TaskContext | None:
    """Return the active TaskContext, or None if not inside a task boundary."""
    return _CURRENT_TASK.get()


def _check_active_guardrail() -> None:
    """Check guardrail thresholds for the active task. Call before each LLM call.

    Per D-08: raises AEPGuardrailBreach if the active task's iteration count
    or cost exceeds the configured thresholds. No-op if no active task or
    no guardrail configured.
    """
    ctx = _CURRENT_TASK.get()
    if ctx is None:
        return
    config = get_config()
    if config is None:
        return
    guardrail = config.guardrail
    result = check_guardrail(ctx, guardrail)
    if result is not None:
        warnings.warn(result, UserWarning, stacklevel=3)
