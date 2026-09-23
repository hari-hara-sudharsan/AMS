"""B10: a Langfuse failure while posting the breach score must NOT mask the
guardrail enforcement. check_guardrail must still raise AEPGuardrailBreach.
"""
import pytest
from unittest.mock import patch

from ae._exceptions import AEPGuardrailBreach
from ae._config import GuardrailConfig
from ae._context import TaskContext
import ae._guardrail as g


def test_langfuse_failure_does_not_mask_iteration_breach():
    ctx = TaskContext(task_id="t-b10", iterations=11)
    guard = GuardrailConfig(max_iterations=10, on_breach="abort")
    with patch.object(g, "post_trace_score", side_effect=RuntimeError("langfuse down")):
        with pytest.raises(AEPGuardrailBreach) as exc_info:
            g.check_guardrail(ctx, guard)
    assert exc_info.value.threshold == "max_iterations"


def test_langfuse_failure_does_not_mask_cost_breach():
    ctx = TaskContext(task_id="t-b10c", cost_usd=2.0)
    guard = GuardrailConfig(max_cost_usd=1.0, on_breach="abort")
    with patch.object(g, "post_trace_score", side_effect=RuntimeError("langfuse down")):
        with pytest.raises(AEPGuardrailBreach) as exc_info:
            g.check_guardrail(ctx, guard)
    assert exc_info.value.threshold == "max_cost_usd"
