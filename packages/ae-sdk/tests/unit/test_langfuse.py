"""Tests for ae._langfuse: Langfuse v4 score posting (SDK-06, SDK-08)."""

import pytest
from unittest.mock import MagicMock, patch


def test_post_trace_score_calls_create_score(mock_langfuse_client):
    """post_trace_score() calls langfuse.create_score() with correct args (SDK-08)."""
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        from ae._langfuse import post_trace_score
        post_trace_score(task_id="task-abc", status="success", score=0.9)

    mock_langfuse_client.create_score.assert_called_once_with(
        trace_id="task-abc",
        name="outcome",
        value=0.9,
        data_type="NUMERIC",
        comment="success",
    )


def test_post_trace_score_does_not_flush_by_default(mock_langfuse_client, monkeypatch):
    """post_trace_score() avoids Cloud flush latency by default (MONITOR hot path)."""
    monkeypatch.delenv("AEP_LANGFUSE_SCORE_FLUSH", raising=False)
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        from ae._langfuse import post_trace_score
        post_trace_score(task_id="task-abc", status="success", score=1.0)

    mock_langfuse_client.flush.assert_not_called()


def test_post_trace_score_flushes_when_requested(mock_langfuse_client):
    """post_trace_score(flush=True) preserves synchronous delivery for scripts/tests."""
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        from ae._langfuse import post_trace_score
        post_trace_score(task_id="task-abc", status="success", score=1.0, flush=True)

    mock_langfuse_client.flush.assert_called_once()


def test_post_trace_score_flushes_when_env_enabled(mock_langfuse_client, monkeypatch):
    """AEP_LANGFUSE_SCORE_FLUSH enables compatibility flushing without code changes."""
    monkeypatch.setenv("AEP_LANGFUSE_SCORE_FLUSH", "true")
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        from ae._langfuse import post_trace_score
        post_trace_score(task_id="task-abc", status="success", score=1.0)

    mock_langfuse_client.flush.assert_called_once()


def test_ae_flush_flushes_langfuse_client(mock_langfuse_client):
    """ae.flush() gives short-lived scripts an explicit delivery barrier."""
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        import ae
        ae.flush()

    mock_langfuse_client.flush.assert_called_once()


def test_ae_outcome_delegates_to_post_trace_score(mock_langfuse_client):
    """ae.outcome() is a public wrapper around post_trace_score() (SDK-08)."""
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        import ae
        ae.outcome(task_id="task-def", status="failure", score=0.2)

    mock_langfuse_client.create_score.assert_called_once_with(
        trace_id="task-def",
        name="outcome",
        value=0.2,
        data_type="NUMERIC",
        comment="failure",
    )


def test_post_trace_score_none_score(mock_langfuse_client):
    """post_trace_score() with score=None uses value=0.0 (graceful fallback)."""
    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        from ae._langfuse import post_trace_score
        # Should not raise
        post_trace_score(task_id="task-xyz", status="unknown", score=None)
    mock_langfuse_client.create_score.assert_called_once()


def test_set_outcome_on_task_context(mock_langfuse_client):
    """TaskContext.set_outcome() calls post_trace_score with self.task_id (SDK-06)."""
    from ae._context import TaskContext
    ctx = TaskContext(task_id="ctx-task-001", feature="f", usecase="u", agent_name="a")

    with patch("ae._langfuse.get_client", return_value=mock_langfuse_client):
        ctx.set_outcome(status="success", score=0.95)

    mock_langfuse_client.create_score.assert_called_once_with(
        trace_id="ctx-task-001",
        name="outcome",
        value=0.95,
        data_type="NUMERIC",
        comment="success",
    )


def test_get_langfuse_client_uses_get_client_not_constructor():
    """get_langfuse_client() uses langfuse.get_client() NOT Langfuse() (v4 API)."""
    # Verify the implementation uses the correct v4 entry point
    import inspect
    import ae._langfuse as lf_module
    source = inspect.getsource(lf_module)
    # Must use get_client (v4 API)
    assert "get_client" in source, "Must use langfuse.get_client() — NOT Langfuse() constructor (v4 API)"
    # Must NOT use Langfuse() constructor (v3 — broken in v4)
    assert "Langfuse()" not in source, "Must NOT use Langfuse() constructor — v3 API, broken in v4"
