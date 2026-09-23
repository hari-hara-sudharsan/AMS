"""Six-tag metadata builder for LiteLLM request metadata injection.

Per D-09: tags + task_id are injected into LiteLLM request metadata as:
    extra_body={"metadata": build_metadata(ctx, global_tags)}

LiteLLM forwards metadata.tags to Langfuse trace tags.
LiteLLM forwards metadata.trace_id to Langfuse trace ID (so task_id = trace ID).
"""

from __future__ import annotations

from typing import Any

from ae._context import TaskContext
from ae._exceptions import AEPMissingTagError
from ae._registration import capture_system_prompt

_REQUIRED_TAG_KEYS = ("ae.project", "ae.environment", "ae.team", "ae.feature", "ae.usecase", "ae.agent_name")


def _extract_system_prompt(messages: list[Any]) -> str | None:
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text") or None
            return str(content) if content else None
    return None


def build_metadata(
    ctx: TaskContext,
    global_tags: dict[str, Any],
    messages: list[Any] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Assemble the LiteLLM request metadata dict for Langfuse forwarding.

    Per SDK-05: six tags are always injected: ae.project, ae.environment,
    ae.team, ae.feature, ae.usecase, ae.agent_name.

    Per D-09: tags are formatted as "key:value" strings in a list.
    LiteLLM's langfuse callback forwards this list to Langfuse as trace tags.

    Args:
        ctx: Active TaskContext (task_id, feature, usecase, agent_name, extra_tags).
        global_tags: Dict from AEPConfig.default_tags + project/environment.
            Required keys: project, environment, team.
        messages: Optional messages list — system prompt extracted and captured in CP.
        model: Optional model name — stored on agent record in CP.

    Returns:
        dict suitable for use as: extra_body={"metadata": <return value>}

    Raises:
        AEPMissingTagError: if any of the 6 mandatory tags resolves to empty.
    """
    resolved = {
        "ae.project":      global_tags.get("project", ""),
        "ae.environment":  global_tags.get("environment", ""),
        "ae.team":         global_tags.get("team", "default"),
        "ae.feature":      ctx.feature,
        "ae.usecase":      ctx.usecase,
        "ae.agent_name":   ctx.agent_name,
    }
    missing = [k for k in _REQUIRED_TAG_KEYS if not resolved[k] or not str(resolved[k]).strip()]
    if missing:
        raise AEPMissingTagError(missing)

    if messages:
        system_prompt = _extract_system_prompt(messages)
        if system_prompt:
            capture_system_prompt(ctx.feature, ctx.agent_name, system_prompt, model)

    tags_dict: dict[str, Any] = dict(resolved)

    # Core six tags (SDK-05)
    tags: list[str] = [f"{k}:{resolved[k]}" for k in _REQUIRED_TAG_KEYS]

    # Optional ae.user_segment (not mandatory — emitted only when provided).
    if getattr(ctx, "user_segment", "") and str(ctx.user_segment).strip():
        tags.append(f"ae.user_segment:{ctx.user_segment}")

    # ae.iterations as a tag so fetch_traces() can surface it for tail-risk p99_iterations.
    # Written on every LLM call — Langfuse merges tags across calls sharing the same
    # trace_id, so the final trace will carry tags for each observed iteration count
    # (e.g. "ae.iterations:1", "ae.iterations:2", "ae.iterations:3"). compute.py reads
    # the MAX value to get total calls per task.
    tags.append(f"ae.iterations:{ctx.iterations}")

    # ae.retries: failure→re-attempt transitions (agent retry loop depth).
    # Incremented in _prepare/_tool BEFORE this metadata is built, so the stamp on
    # each call already includes a retry triggered by the immediately preceding
    # failure. Economics reads MAX per task (read_model_sessions._RETRY_EXPR).
    tags.append(f"ae.retries:{ctx.retries}")

    # ae.tool_repeats: consecutive same-tool invocations (repeated-tool-calling
    # loop signal, hash-compared locally — tool identity never emitted). Stamped
    # only when > 0 to keep the tag list lean.
    if getattr(ctx, "tool_repeats", 0) > 0:
        tags.append(f"ae.tool_repeats:{ctx.tool_repeats}")

    # ae.task_id as a tag so it lands in request_tags in LiteLLM spend logs.
    # Without this, task_id is sent only as a metadata dict key (ae_task_id) which
    # LiteLLM doesn't copy into request_tags — so llm_call_facts.task_id stays NULL
    # and the per-task MAX iterations query cannot group calls by task.
    tags.append(f"ae.task_id:{ctx.task_id}")

    # Network-run session grouping. session_id defaults to task_id (one task ==
    # one session) but multi-agent networks pass a shared session_id so all
    # sub-agent tasks of one run aggregate as one session in economics.
    # Emitted BOTH as metadata.session_id (LiteLLM forwards it to the Langfuse
    # session + SpendLogs session column) AND as an ae.session_id tag so it
    # survives into request_tags (same reason as ae.task_id above).
    session_id = getattr(ctx, "session_id", "") or ctx.task_id
    tags.append(f"ae.session_id:{session_id}")

    # Late-bound extra tags from t.tag() calls (SDK-06)
    for key, value in ctx.extra_tags.items():
        tags.append(f"{key}:{value}")
        tags_dict[str(key)] = value

    return {
        "tags": tags,
        "tags_dict": tags_dict,
        "ae_task_id": ctx.task_id,
        # LiteLLM forwards trace_id to Langfuse trace ID — makes task_id == Langfuse trace ID
        "trace_id": ctx.task_id,
        # session_id groups multiple tasks into a logical session (shared across
        # a multi-agent network run when the caller passes session_id; otherwise
        # equals task_id — the pre-existing one-task-one-session behavior)
        "session_id": session_id,
        # generation_name labels the generation in Langfuse UI
        "generation_name": ctx.usecase,
        # ae.iterations: LLM call count within this task boundary. Written on every call
        # so the final Langfuse trace metadata reflects the total iteration count.
        # Consumed by economics service compute.py to derive p99_iterations.
        "ae.iterations": ctx.iterations,
        # ae.retries: failure-driven re-attempts within this task (retry loop count).
        "ae.retries": ctx.retries,
        # ae.tool_repeats: consecutive same-tool call count (repeat-loop signal).
        "ae.tool_repeats": getattr(ctx, "tool_repeats", 0),
    }
