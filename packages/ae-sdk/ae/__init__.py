"""Agent Economics Platform SDK."""

from ae._config import AEPConfig, GuardrailConfig, get_config, set_config
from ae._context import TaskContext, _CURRENT_TASK
from ae._exceptions import AEPGuardrailBreach, AEPMissingTagError
from ae._init_impl import init
from ae._instrument import instrument
from ae._langfuse import flush_langfuse as flush
from ae._langfuse import post_trace_score as _post_trace_score
from ae._task import task
from ae._tool import tool

__version__ = "0.1.0"


def outcome(task_id: str, status: str, score: float | None = None) -> None:
    """Post an out-of-band outcome signal to Langfuse (SDK-08).

    Use when the business result arrives after the task boundary closes.
    For inline outcomes within a task, use t.set_outcome() on the TaskContext.

    Args:
        task_id: The task_id from ae.task() context — equals the Langfuse trace_id.
        status: Outcome label (e.g., "success", "failure", "partial").
        score: Numeric quality score [0.0, 1.0]. Optional.
    """
    _post_trace_score(task_id=task_id, status=status, score=score)

__all__ = [
    "init",
    "instrument",
    "task",
    "tool",
    "outcome",
    "flush",
    "AEPConfig",
    "GuardrailConfig",
    "AEPGuardrailBreach",
    "AEPMissingTagError",
    "TaskContext",
]
