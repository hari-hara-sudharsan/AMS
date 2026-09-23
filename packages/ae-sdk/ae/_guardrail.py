"""Local guardrail enforcement for per-task thresholds (SDK-07).

Per D-08: checks use local TaskContext counters (iterations, cost_usd).
No live /key/info API call per LLM request — LiteLLM budget bypass bugs
make remote enforcement unreliable (issues #26672, #27381, #27735).

This module is called by _task.py before each LLM call leaves the process.

Phase 2 addition: when a breach occurs (on_breach="abort"), a
"guardrail_breach" score is posted to Langfuse so the Economics Service
can detect breached traces via fetch_guardrail_breaches() for AN-03.
"""

from __future__ import annotations

import logging

from ae._config import GuardrailConfig
from ae._context import TaskContext
from ae._exceptions import AEPGuardrailBreach
from ae._langfuse import post_trace_score

logger = logging.getLogger(__name__)


def _post_breach_score(ctx: TaskContext) -> None:
    """Post the guardrail_breach score — best-effort.

    B10: telemetry MUST NOT mask enforcement. Previously post_trace_score ran
    before `raise AEPGuardrailBreach`; if Langfuse was unreachable it raised and
    the breach was never enforced. Swallow any telemetry error here so the raise
    that follows always fires.
    """
    try:
        post_trace_score(task_id=ctx.task_id, status="breach", score=1.0, score_name="guardrail_breach")
    except Exception as exc:  # noqa: BLE001 — never let telemetry block enforcement
        logger.warning("guardrail: failed to post breach score for task %s: %s", ctx.task_id, exc)


def check_guardrail(
    ctx: TaskContext,
    guard: GuardrailConfig | None,
) -> str | None:
    """Check local guardrail thresholds. Raises AEPGuardrailBreach if exceeded.

    Per D-08: this is the PRIMARY enforcement layer. LiteLLM virtual key
    max_budget is a secondary accounting signal only (has active bypass bugs).

    When on_breach="abort" and threshold exceeded:
      1. Posts a guardrail_breach score to Langfuse (value=1.0, name="guardrail_breach")
      2. Raises AEPGuardrailBreach

    When on_breach="warn" and threshold exceeded:
      Returns a warning string (no score posted — warn is not a breach).

    Args:
        ctx: Active TaskContext with current iteration and cost counters.
        guard: GuardrailConfig with thresholds. If None, no enforcement.

    Returns:
        None if within thresholds (or no guardrail configured).
        Warning string if on_breach="warn" and threshold exceeded.

    Raises:
        AEPGuardrailBreach: If on_breach="abort" and a threshold is exceeded.
    """
    if guard is None:
        return None

    # Check max_iterations
    if guard.max_iterations is not None and ctx.iterations > guard.max_iterations:
        msg = (
            f"Task {ctx.task_id} exceeded max_iterations "
            f"({ctx.iterations} > {guard.max_iterations})"
        )
        if guard.on_breach == "abort":
            _post_breach_score(ctx)
            raise AEPGuardrailBreach(
                reason=msg,
                task_id=ctx.task_id,
                threshold="max_iterations",
                value=float(ctx.iterations),
            )
        # on_breach == "warn"
        return f"WARNING: {msg}"

    # Check max_cost_usd
    if guard.max_cost_usd is not None and ctx.cost_usd > guard.max_cost_usd:
        msg = (
            f"Task {ctx.task_id} exceeded max_cost_usd "
            f"(${ctx.cost_usd:.4f} > ${guard.max_cost_usd:.4f})"
        )
        if guard.on_breach == "abort":
            _post_breach_score(ctx)
            raise AEPGuardrailBreach(
                reason=msg,
                task_id=ctx.task_id,
                threshold="max_cost_usd",
                value=ctx.cost_usd,
            )
        # on_breach == "warn"
        return f"WARNING: {msg}"

    return None
