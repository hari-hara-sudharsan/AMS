"""Tests for ae._guardrail: AEPGuardrailBreach enforcement (SDK-07)."""

import pytest
from unittest.mock import patch, MagicMock
from ae._exceptions import AEPGuardrailBreach
from ae._config import GuardrailConfig
from ae._context import TaskContext
from ae._guardrail import check_guardrail


def test_guardrail_breach_exception_fields():
    """AEPGuardrailBreach carries structured fields."""
    exc = AEPGuardrailBreach(
        reason="max_iterations exceeded",
        task_id="task-001",
        threshold="max_iterations",
        value=11.0,
    )
    assert exc.task_id == "task-001"
    assert exc.threshold == "max_iterations"
    assert "max_iterations exceeded" in str(exc)


def test_iterations_breach_raises():
    """check_guardrail() raises AEPGuardrailBreach when iterations > max_iterations (SDK-07)."""
    ctx = TaskContext(task_id="t-001", iterations=11)
    guard = GuardrailConfig(max_iterations=10, on_breach="abort")
    with pytest.raises(AEPGuardrailBreach) as exc_info:
        check_guardrail(ctx, guard)
    assert exc_info.value.threshold == "max_iterations"
    assert exc_info.value.value == 11.0


def test_cost_breach_raises():
    """check_guardrail() raises AEPGuardrailBreach when cost_usd > max_cost_usd (SDK-07)."""
    ctx = TaskContext(task_id="t-002", cost_usd=1.5)
    guard = GuardrailConfig(max_cost_usd=1.0, on_breach="abort")
    with pytest.raises(AEPGuardrailBreach) as exc_info:
        check_guardrail(ctx, guard)
    assert exc_info.value.threshold == "max_cost_usd"
    assert exc_info.value.value == pytest.approx(1.5)


def test_warn_mode_does_not_raise():
    """check_guardrail() does not raise when on_breach='warn' (SDK-07)."""
    ctx = TaskContext(task_id="t-003", iterations=99)
    guard = GuardrailConfig(max_iterations=10, on_breach="warn")
    # Must not raise
    result = check_guardrail(ctx, guard)
    assert result is not None  # returns a warning message


def test_no_guardrail_configured():
    """check_guardrail(ctx, None) returns None safely (SDK-07)."""
    ctx = TaskContext(task_id="t-004", iterations=999, cost_usd=999.0)
    result = check_guardrail(ctx, None)
    assert result is None


def test_below_threshold_no_raise():
    """check_guardrail() does not raise when values are within threshold."""
    ctx = TaskContext(task_id="t-005", iterations=5, cost_usd=0.5)
    guard = GuardrailConfig(max_iterations=10, max_cost_usd=1.0, on_breach="abort")
    result = check_guardrail(ctx, guard)
    assert result is None


def test_null_threshold_not_enforced():
    """check_guardrail() skips enforcement when threshold is None (not configured)."""
    ctx = TaskContext(task_id="t-006", iterations=999)
    guard = GuardrailConfig(max_iterations=None, on_breach="abort")
    result = check_guardrail(ctx, guard)
    assert result is None


# AN-03: guardrail_breach score posting tests


def test_guardrail_breach_posts_langfuse_score():
    """AN-03 signal: guardrail_breach score is posted before raise."""
    ctx = MagicMock(spec=TaskContext)
    ctx.task_id = "task-123"
    ctx.iterations = 6
    ctx.cost_usd = 0.0
    guard = GuardrailConfig(max_iterations=5, on_breach="abort")

    with patch("ae._guardrail.post_trace_score") as mock_post:
        try:
            check_guardrail(ctx, guard)
        except AEPGuardrailBreach:
            pass

    mock_post.assert_called_once_with(
        task_id="task-123",
        status="breach",
        score=1.0,
        score_name="guardrail_breach",
    )


def test_guardrail_warn_does_not_post_score():
    """on_breach='warn' must NOT post a guardrail_breach score."""
    ctx = MagicMock(spec=TaskContext)
    ctx.task_id = "task-456"
    ctx.iterations = 6
    ctx.cost_usd = 0.0
    guard = GuardrailConfig(max_iterations=5, on_breach="warn")

    with patch("ae._guardrail.post_trace_score") as mock_post:
        result = check_guardrail(ctx, guard)

    assert "WARNING" in result
    mock_post.assert_not_called()


def test_cost_breach_posts_langfuse_score():
    """AN-03 signal: guardrail_breach score is posted on cost_usd breach."""
    ctx = MagicMock(spec=TaskContext)
    ctx.task_id = "task-789"
    ctx.iterations = 0
    ctx.cost_usd = 2.5
    guard = GuardrailConfig(max_cost_usd=1.0, on_breach="abort")

    with patch("ae._guardrail.post_trace_score") as mock_post:
        try:
            check_guardrail(ctx, guard)
        except AEPGuardrailBreach:
            pass

    mock_post.assert_called_once_with(
        task_id="task-789",
        status="breach",
        score=1.0,
        score_name="guardrail_breach",
    )
