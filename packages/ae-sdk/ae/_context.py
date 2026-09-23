"""Task context propagation using Python contextvars (PEP 567).

Using ContextVar instead of threading.local because:
1. asyncio copies context snapshot when spawning tasks (create_task)
2. asyncio.to_thread() inherits context automatically (Python 3.9+)
3. threading.local loses context across await boundaries
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TaskContext:
    """Active task state, held in _CURRENT_TASK ContextVar."""
    task_id: str = ""
    feature: str = ""
    usecase: str = ""
    agent_name: str = ""
    # Optional end-user cohort tag (ae.user_segment). Not mandatory — when set
    # it is emitted as a filterable Langfuse tag for attribution break-downs.
    user_segment: str = ""
    # Optional network-run grouping ID. When multiple tasks (e.g. sub-agents of
    # one multi-agent network run) share a session_id, economics can aggregate
    # their cost as one session. Empty → falls back to task_id in build_metadata
    # (one task == one session, the pre-existing behavior).
    session_id: str = ""
    # Guardrail counters (D-08: local enforcement)
    iterations: int = 0
    tokens_used: int = 0
    cost_usd: float = 0.0
    # Agent retry-loop counters: a "retry" is a re-execution (LLM or tool call)
    # that starts while pending_failure is set — i.e. the agent read an error,
    # self-corrected, and tried again. Normal multi-step reasoning (no failures)
    # keeps retries at 0, so retries distinguishes retry loops from deep reasoning.
    retries: int = 0
    tool_failures: int = 0
    failed_llm_calls: int = 0
    pending_failure: bool = False
    # Repeated-tool-call loop signal: consecutive invocations of the SAME tool
    # within one task indicate a stuck/repeat loop even without explicit errors.
    # Only a hash of the tool identity is kept in memory (never emitted) —
    # tool_repeats counts same-as-previous transitions.
    tool_calls: int = 0
    tool_repeats: int = 0
    _last_tool_hash: str = field(default="", repr=False)
    # Late-bound tags (SDK-06: t.tag())
    extra_tags: dict[str, Any] = field(default_factory=dict)

    def tag(self, **kwargs: Any) -> None:
        """Update extra_tags with late-bound key-value pairs (SDK-06: t.tag()).

        Tags added here appear in build_metadata() output and are forwarded
        to Langfuse trace metadata on the next LLM call.
        """
        self.extra_tags.update(kwargs)

    def report_failure(self) -> None:
        """Explicitly record a step failure for retry-loop detection.

        Use for failures the SDK cannot observe automatically: an LLM-as-judge
        rejecting a draft, a business-rule check failing, a tool returning an
        error value from undecorated code. The next attempt (LLM call or
        @ae.tool call) will count as a retry (ctx.retries += 1).
        Local-only — no network calls.
        """
        self.tool_failures += 1
        self.pending_failure = True

    def set_outcome(self, status: str, score: float | None = None) -> None:
        """Post an inline outcome score to Langfuse (SDK-06: t.set_outcome()).

        Posts a Langfuse score keyed by this task's task_id.
        Call this when the business result is known within the task boundary.
        For out-of-band signals after the task closes, use ae.outcome().

        Args:
            status: Outcome label (e.g., "success", "failure", "partial").
            score: Numeric quality score [0.0, 1.0]. Optional.
        """
        from ae._langfuse import post_trace_score
        post_trace_score(task_id=self.task_id, status=status, score=score)


# The single ContextVar for task propagation
_CURRENT_TASK: contextvars.ContextVar[TaskContext | None] = contextvars.ContextVar(
    "_CURRENT_TASK", default=None
)
