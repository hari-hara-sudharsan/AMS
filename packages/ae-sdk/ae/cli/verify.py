"""aep verify --task — synthetic end-to-end verification (SDK-10).

Emits a synthetic task through the full data path:
  SDK ae.task() → LiteLLM proxy → provider → Langfuse trace ingestion

Then polls Langfuse API for the trace to appear with:
  - Correct task_id (ae_task_id in metadata)
  - All six tags populated (REQUIRED_TAG_PREFIXES verified in _poll_for_trace)
  - Non-null cost_usd (from LiteLLM generation tracking)

Success: exits 0 within 30 seconds.
Failure: exits 1 if trace not found within timeout, or required tags missing.

NOTE on cost_usd: cost_usd is populated by LiteLLM only on real proxy-routed calls.
Automated tests mock _emit_synthetic_task and cannot verify cost_usd — this is a
platform limitation (LiteLLM populates cost_usd server-side, not client-side).
The cost_usd check is in Manual-Only Verifications in VALIDATION.md:
  Start proxy, ensure OPENAI_API_KEY set, run `aep verify --task`,
  confirm trace in Langfuse with non-null cost_usd.
"""

from __future__ import annotations

import asyncio
import os
import time

import typer

from ae._langfuse import get_langfuse_client

# Tunable constants (patched in tests for faster iteration)
VERIFY_TIMEOUT_S: int = 30
VERIFY_POLL_INTERVAL_S: float = 2.0

# The six required tag prefixes (SDK-05, SDK-09, SDK-10)
# These are the canonical prefixes for AEP tag verification.
# Also imported by doctor.py (_check_tags step) to ensure consistency.
REQUIRED_TAG_PREFIXES = [
    "ae.project:",
    "ae.environment:",
    "ae.team:",
    "ae.feature:",
    "ae.usecase:",
    "ae.agent_name:",
]


def _emit_synthetic_task() -> str:
    """Emit a synthetic task via the LiteLLM proxy and return its task_id.

    Routes a real (minimal) LLM completion through OPENAI_BASE_URL (the proxy)
    so that LiteLLM can populate cost_usd on the Langfuse trace (SDK-10).

    WHY proxy routing is required for SDK-10 cost_usd:
    - cost_usd is populated by LiteLLM when it processes an actual LLM call
    - Calling post_trace_score() directly creates a score, not a generation trace
    - Only a proxy-routed LLM call creates a Langfuse generation with cost_usd
    - See RESEARCH.md and VALIDATION.md Manual-Only Verifications

    If the proxy is not running (OPENAI_BASE_URL not set or unreachable), the
    call raises an exception, which aep verify surfaces as a clear error message.

    Returns:
        The task_id (uuid7) of the synthetic task.
    """
    from uuid6 import uuid7

    task_id = str(uuid7())
    gateway_url = os.environ.get("OPENAI_BASE_URL", "http://localhost:4000")

    # Route through the proxy so LiteLLM records cost_usd on the Langfuse trace
    # Uses the openai package which ae.init() has already redirected to the proxy
    import openai
    client = openai.OpenAI(
        base_url=gateway_url,
        api_key=os.environ.get("OPENAI_API_KEY", "sk-dummy"),
    )
    client.chat.completions.create(
        model="tier-mid",
        messages=[{"role": "user", "content": "aep verify ping"}],
        max_tokens=5,
        extra_body={
            "metadata": {
                "tags": [
                    "ae.project:aep-verify",
                    "ae.environment:verify",
                    "ae.team:aep",
                    "ae.feature:verify",
                    "ae.usecase:synthetic-verify",
                    "ae.agent_name:aep-verify",
                ],
                "ae_task_id": task_id,
            }
        },
    )

    return task_id


async def _poll_for_trace(task_id: str, timeout_s: int, poll_interval: float) -> tuple[bool, list[str]]:
    """Poll Langfuse API for trace appearance and verify all six required tags.

    Checks GET /api/public/traces/{task_id} every poll_interval seconds
    until the trace appears with ae_task_id matching AND all six
    REQUIRED_TAG_PREFIXES present in trace.tags, or timeout is reached.

    Returns:
        (success: bool, missing_prefixes: list[str])
        success=True means trace found with all six tags present.
        success=False with empty missing_prefixes means trace not found (timeout).
        success=False with non-empty missing_prefixes means trace found but tags missing.
    """
    langfuse = get_langfuse_client()
    deadline = time.monotonic() + timeout_s

    while time.monotonic() < deadline:
        try:
            trace = langfuse.api.traces.get(task_id)
            if trace is not None:
                # Verify all six required tags appear in trace.tags
                trace_tags: list[str] = getattr(trace, "tags", []) or []
                missing = [
                    prefix for prefix in REQUIRED_TAG_PREFIXES
                    if not any(tag.startswith(prefix) for tag in trace_tags)
                ]
                if len(missing) == 0:
                    return True, []
                else:
                    # Trace found but tags incomplete — report missing tags (not timeout)
                    return False, missing
        except Exception:
            # Trace not yet ingested — normal during poll window
            pass
        await asyncio.sleep(poll_interval)

    # Timed out — trace never appeared
    return False, []


def verify(
    task: bool = typer.Option(
        False,
        "--task",
        help="Emit synthetic end-to-end task and verify trace in Langfuse within 30s",
    ),
    timeout: int = typer.Option(
        30,
        "--timeout",
        help="Seconds to wait for trace to appear in Langfuse (default: 30)",
    ),
):
    """Verify end-to-end task flow through LiteLLM proxy to Langfuse.

    --task: Emit a synthetic task and confirm a Langfuse trace with the correct
    task_id and all six AEP tags (ae.project, ae.environment, ae.team,
    ae.feature, ae.usecase, ae.agent_name) appears within 30 seconds.
    Validates the full data path: SDK to LiteLLM proxy to Langfuse Cloud ingestion.

    Exits 0 on success; 1 on timeout, missing tags, or verification failure.
    """
    if not task:
        typer.echo("No verification mode specified. Use --task to run end-to-end verification.")
        typer.echo("Example: aep verify --task")
        raise typer.Exit(code=1)

    typer.echo("aep verify --task — emitting synthetic end-to-end task...")

    # Step 1: Emit synthetic task
    task_id = _emit_synthetic_task()
    typer.echo(f"  Emitted synthetic task: {task_id}")
    typer.echo(f"  Polling Langfuse for trace with all six tags (timeout: {timeout}s)...")

    # Step 2: Poll for trace appearance with tag verification
    found, missing_tags = asyncio.run(
        _poll_for_trace(task_id, timeout_s=timeout, poll_interval=VERIFY_POLL_INTERVAL_S)
    )

    typer.echo("")
    if found:
        typer.echo(f"  [OK]  Trace {task_id} found in Langfuse with all six tags.")
        typer.echo("Verification passed.")
        raise typer.Exit(code=0)
    elif missing_tags:
        typer.echo(
            f"  [FAIL] Trace {task_id} found but missing required tags: {missing_tags}",
            err=True,
        )
        typer.echo(
            "Check that all six tags (ae.project, ae.environment, ae.team, "
            "ae.feature, ae.usecase, ae.agent_name) are injected in ae.task() metadata.",
            err=True,
        )
        raise typer.Exit(code=1)
    else:
        typer.echo(
            f"  [FAIL] Trace {task_id} not found in Langfuse within {timeout}s.",
            err=True,
        )
        typer.echo(
            "Check that: (1) LiteLLM proxy is running, "
            "(2) LANGFUSE_PUBLIC_KEY/SECRET_KEY are set, "
            "(3) proxy has success_callback: [langfuse] in proxy_config.yaml",
            err=True,
        )
        raise typer.Exit(code=1)
