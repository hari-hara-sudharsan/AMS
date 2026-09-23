"""Integration tests for `aep doctor` command (SDK-09)."""

import pytest
from typer.testing import CliRunner
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from ae.cli import app

runner = CliRunner()


def test_doctor_help_available():
    """aep doctor --help exits 0."""
    result = runner.invoke(app, ["doctor", "--help"])
    assert result.exit_code == 0
    assert "doctor" in result.output.lower() or "gateway" in result.output.lower()


def test_doctor_unreachable_proxy_nonzero_exit():
    """aep doctor returns non-zero exit when proxy is unreachable (SDK-09)."""
    # Use a port that's not listening to guarantee connection refused
    result = runner.invoke(app, ["doctor", "--gateway-url", "http://localhost:19999"])
    assert result.exit_code != 0


def test_doctor_all_green_exits_zero():
    """aep doctor exits 0 when proxy and Langfuse both respond 200 (SDK-09 checks 1+2)."""
    mock_response_200 = MagicMock()
    mock_response_200.status_code = 200
    mock_response_200.text = '{"status": "healthy"}'

    with patch("ae.cli.doctor.httpx.AsyncClient") as mock_client_class:
        # Remove Langfuse keys so check 3 is skipped
        import os
        env_backup = {}
        for key in ["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"]:
            env_backup[key] = os.environ.pop(key, None)

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(return_value=mock_response_200)
        mock_client_class.return_value = mock_client

        result = runner.invoke(app, [
            "doctor",
            "--gateway-url", "http://localhost:4000",
            "--langfuse-host", "https://cloud.langfuse.com",
        ])

        # Restore env
        for key, val in env_backup.items():
            if val is not None:
                os.environ[key] = val

    assert result.exit_code == 0


def test_doctor_proxy_fail_langfuse_ok_nonzero():
    """aep doctor returns non-zero when proxy fails even if Langfuse responds (SDK-09)."""
    mock_ok = MagicMock()
    mock_ok.status_code = 200

    mock_fail = MagicMock()
    mock_fail.status_code = 503

    call_count = [0]

    async def mock_get(url, *args, **kwargs):
        call_count[0] += 1
        if "health" in url and "langfuse" not in url and "cloud" not in url:
            return mock_fail  # proxy fails
        return mock_ok  # Langfuse passes

    with patch("ae.cli.doctor.httpx.AsyncClient") as mock_client_class:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(side_effect=mock_get)
        mock_client_class.return_value = mock_client

        result = runner.invoke(app, [
            "doctor",
            "--gateway-url", "http://localhost:4000",
            "--langfuse-host", "https://cloud.langfuse.com",
        ])
    assert result.exit_code != 0


def test_doctor_check3_tag_verification_passes():
    """aep doctor check 3 exits 0 when all six tags appear in Langfuse trace (SDK-09)."""
    mock_response_200 = MagicMock()
    mock_response_200.status_code = 200

    mock_trace = MagicMock()
    mock_trace.tags = [
        "ae.project:aep-doctor",
        "ae.environment:doctor",
        "ae.team:aep",
        "ae.feature:doctor",
        "ae.usecase:synthetic-doctor",
        "ae.agent_name:aep-doctor",
    ]
    mock_trace.metadata = {"ae_task_id": "doctor-task-001"}

    with patch("ae.cli.doctor.httpx.AsyncClient") as mock_client_class, \
         patch("ae.cli.doctor._emit_synthetic_task", return_value="doctor-task-001"), \
         patch("ae.cli.doctor._poll_for_trace_with_tags", return_value=(True, [])), \
         patch.dict("os.environ", {
             "LANGFUSE_PUBLIC_KEY": "pk-lf-test",
             "LANGFUSE_SECRET_KEY": "sk-lf-test",
         }):
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(return_value=mock_response_200)
        mock_client_class.return_value = mock_client

        result = runner.invoke(app, [
            "doctor",
            "--gateway-url", "http://localhost:4000",
            "--langfuse-host", "https://cloud.langfuse.com",
        ])
    assert result.exit_code == 0


def test_doctor_check3_tag_verification_fails_missing_tags():
    """aep doctor check 3 exits non-zero when required tags are missing (SDK-09)."""
    mock_response_200 = MagicMock()
    mock_response_200.status_code = 200

    with patch("ae.cli.doctor.httpx.AsyncClient") as mock_client_class, \
         patch("ae.cli.doctor._emit_synthetic_task", return_value="doctor-task-002"), \
         patch("ae.cli.doctor._poll_for_trace_with_tags",
               return_value=(False, ["ae.team:", "ae.usecase:"])), \
         patch.dict("os.environ", {
             "LANGFUSE_PUBLIC_KEY": "pk-lf-test",
             "LANGFUSE_SECRET_KEY": "sk-lf-test",
         }):
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(return_value=mock_response_200)
        mock_client_class.return_value = mock_client

        result = runner.invoke(app, [
            "doctor",
            "--gateway-url", "http://localhost:4000",
            "--langfuse-host", "https://cloud.langfuse.com",
        ])
    assert result.exit_code != 0
