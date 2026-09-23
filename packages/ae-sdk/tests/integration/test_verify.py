"""Integration tests for `aep verify --task` command (SDK-10)."""

import pytest
from typer.testing import CliRunner
from unittest.mock import AsyncMock, MagicMock, patch

from ae.cli import app
from ae.cli.verify import REQUIRED_TAG_PREFIXES

runner = CliRunner()


def test_verify_help_available():
    """aep verify --help exits 0."""
    result = runner.invoke(app, ["verify", "--help"])
    assert result.exit_code == 0


def test_verify_task_trace_found_with_all_tags_exits_zero():
    """aep verify --task exits 0 when trace appears with all six tags (SDK-10)."""
    task_id_captured = []

    # Build a trace with all six required tags
    all_tags = [
        "ae.project:aep-verify",
        "ae.environment:verify",
        "ae.team:aep",
        "ae.feature:verify",
        "ae.usecase:synthetic-verify",
        "ae.agent_name:aep-verify",
    ]

    def mock_traces_get(trace_id):
        task_id_captured.append(trace_id)
        mock_trace = MagicMock()
        mock_trace.metadata = {"ae_task_id": trace_id}
        mock_trace.id = trace_id
        mock_trace.tags = all_tags
        return mock_trace

    mock_lf = MagicMock()
    mock_lf.api.traces.get = mock_traces_get
    mock_lf.create_score = MagicMock()
    mock_lf.flush = MagicMock()

    with patch("ae.cli.verify.get_langfuse_client", return_value=mock_lf), \
         patch("ae.cli.verify._emit_synthetic_task", return_value="synthetic-task-id-001"), \
         patch("asyncio.sleep", new_callable=AsyncMock):
        result = runner.invoke(app, ["verify", "--task"])

    assert result.exit_code == 0, f"Expected 0, got {result.exit_code}: {result.output}"
    assert "synthetic-task-id-001" in result.output or "verified" in result.output.lower()


def test_verify_task_trace_missing_tags_exits_nonzero():
    """aep verify --task exits non-zero when trace appears but tags are missing (SDK-10)."""
    # Trace present but only has 3 of 6 required tags
    partial_tags = [
        "ae.project:aep-verify",
        "ae.environment:verify",
        "ae.team:aep",
        # missing: ae.feature, ae.usecase, ae.agent_name
    ]

    def mock_traces_get(trace_id):
        mock_trace = MagicMock()
        mock_trace.metadata = {"ae_task_id": trace_id}
        mock_trace.id = trace_id
        mock_trace.tags = partial_tags
        return mock_trace

    mock_lf = MagicMock()
    mock_lf.api.traces.get = mock_traces_get

    with patch("ae.cli.verify.get_langfuse_client", return_value=mock_lf), \
         patch("ae.cli.verify._emit_synthetic_task", return_value="partial-tags-task"), \
         patch("ae.cli.verify.VERIFY_TIMEOUT_S", 1), \
         patch("ae.cli.verify.VERIFY_POLL_INTERVAL_S", 0.01):
        result = runner.invoke(app, ["verify", "--task"])

    assert result.exit_code != 0


def test_verify_task_timeout_exits_nonzero():
    """aep verify --task exits non-zero when trace never appears (SDK-10: 30s timeout)."""
    mock_lf = MagicMock()
    mock_lf.api.traces.get = MagicMock(return_value=None)  # trace never appears

    with patch("ae.cli.verify.get_langfuse_client", return_value=mock_lf), \
         patch("ae.cli.verify._emit_synthetic_task", return_value="never-appears-task-id"), \
         patch("ae.cli.verify.VERIFY_TIMEOUT_S", 1), \
         patch("ae.cli.verify.VERIFY_POLL_INTERVAL_S", 0.1):
        result = runner.invoke(app, ["verify", "--task"])

    assert result.exit_code != 0


def test_verify_task_output_contains_task_id():
    """aep verify --task output contains the synthetic task_id used (SDK-10)."""
    all_tags = [
        "ae.project:aep-verify",
        "ae.environment:verify",
        "ae.team:aep",
        "ae.feature:verify",
        "ae.usecase:synthetic-verify",
        "ae.agent_name:aep-verify",
    ]
    mock_lf = MagicMock()
    mock_trace = MagicMock()
    mock_trace.metadata = {"ae_task_id": "test-task-xyz"}
    mock_trace.id = "test-task-xyz"
    mock_trace.tags = all_tags
    mock_lf.api.traces.get = MagicMock(return_value=mock_trace)

    with patch("ae.cli.verify.get_langfuse_client", return_value=mock_lf), \
         patch("ae.cli.verify._emit_synthetic_task", return_value="test-task-xyz"):
        result = runner.invoke(app, ["verify", "--task"])

    assert "test-task-xyz" in result.output


def test_required_tag_prefixes_count():
    """REQUIRED_TAG_PREFIXES contains exactly the six required tags (SDK-10)."""
    assert len(REQUIRED_TAG_PREFIXES) == 6
    assert "ae.project:" in REQUIRED_TAG_PREFIXES
    assert "ae.environment:" in REQUIRED_TAG_PREFIXES
    assert "ae.team:" in REQUIRED_TAG_PREFIXES
    assert "ae.feature:" in REQUIRED_TAG_PREFIXES
    assert "ae.usecase:" in REQUIRED_TAG_PREFIXES
    assert "ae.agent_name:" in REQUIRED_TAG_PREFIXES
