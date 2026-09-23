"""aep doctor — verify AEP infrastructure connectivity (SDK-09).

Checks:
  1. LiteLLM proxy /health — is the gateway running and reachable?
  2. Langfuse Cloud /api/public/health — is Langfuse accessible?
  3. Tag propagation — emit a synthetic generation and confirm all six tags
     (ae.project, ae.environment, ae.team, ae.feature, ae.usecase, ae.agent_name)
     appear in the Langfuse trace within 30 seconds.

Check 3 requires LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY to be set.
When credentials are absent, check 3 is skipped with a visible notice.

This is a PURE VERIFICATION tool — it checks an already-running proxy.
It does NOT start processes or generate proxy_config.yaml.
For setup instructions, see services/gateway/.env.example.

Per RESEARCH.md Open Question 4: aep doctor does not include --bootstrap flag.
Start the proxy manually: litellm --config services/gateway/proxy_config.yaml --port 4000
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Optional

import httpx
import typer

# Canonical source: verify.py defines REQUIRED_TAG_PREFIXES; doctor.py imports from there
# to ensure a single source of truth for the six required tag prefixes (SDK-09, SDK-10).
from ae.cli.verify import REQUIRED_TAG_PREFIXES  # noqa: F401 (re-exported for consistency)

# Status symbols for terminal output
PASS = "[OK]"
FAIL = "[FAIL]"
SKIP = "[SKIP]"

# Poll constants for check 3 (same defaults as verify.py)
DOCTOR_TAG_TIMEOUT_S: int = 30
DOCTOR_TAG_POLL_INTERVAL_S: float = 2.0


async def _check_proxy(gateway_url: str) -> tuple[bool, str]:
    """Check LiteLLM proxy /health endpoint.

    Returns (success, message) tuple.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            r = await client.get(f"{gateway_url}/health")
            if r.status_code == 200:
                return True, f"Proxy {gateway_url} reachable (HTTP 200)"
            return False, f"Proxy {gateway_url} returned HTTP {r.status_code}"
        except httpx.ConnectError as e:
            return False, f"Proxy {gateway_url} unreachable: {e}"
        except httpx.TimeoutException:
            return False, f"Proxy {gateway_url} timed out after 10s"
        except Exception as e:
            return False, f"Proxy check failed: {e}"


async def _check_langfuse(langfuse_host: str) -> tuple[bool, str]:
    """Check Langfuse Cloud /api/public/health endpoint.

    Returns (success, message) tuple.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            r = await client.get(f"{langfuse_host}/api/public/health")
            if r.status_code == 200:
                return True, f"Langfuse {langfuse_host} reachable (HTTP 200)"
            return False, f"Langfuse {langfuse_host} returned HTTP {r.status_code}"
        except httpx.ConnectError as e:
            return False, f"Langfuse {langfuse_host} unreachable: {e}"
        except httpx.TimeoutException:
            return False, f"Langfuse {langfuse_host} timed out after 10s"
        except Exception as e:
            return False, f"Langfuse check failed: {e}"


def _emit_synthetic_task() -> str:
    """Emit a synthetic generation through the proxy for tag verification.

    Reuses the same proxy-routing logic as verify.py to ensure cost_usd
    is populated on the Langfuse trace. Returns the task_id.
    """
    from ae.cli.verify import _emit_synthetic_task as _verify_emit
    return _verify_emit()


async def _poll_for_trace_with_tags(
    task_id: str,
    timeout_s: int = DOCTOR_TAG_TIMEOUT_S,
    poll_interval: float = DOCTOR_TAG_POLL_INTERVAL_S,
) -> tuple[bool, list[str]]:
    """Poll Langfuse for a trace and verify all six required tags are present.

    Returns:
        (all_tags_present: bool, missing_prefixes: list[str])
        If timed out, returns (False, REQUIRED_TAG_PREFIXES).
    """
    from ae._langfuse import get_langfuse_client
    langfuse = get_langfuse_client()
    deadline = time.monotonic() + timeout_s

    while time.monotonic() < deadline:
        try:
            trace = langfuse.api.traces.get(task_id)
            if trace is not None:
                trace_tags: list[str] = getattr(trace, "tags", []) or []
                missing = [
                    prefix for prefix in REQUIRED_TAG_PREFIXES
                    if not any(tag.startswith(prefix) for tag in trace_tags)
                ]
                return (len(missing) == 0), missing
        except Exception:
            pass  # Not yet ingested — continue polling
        await asyncio.sleep(poll_interval)

    # Timed out — all tags considered missing
    return False, list(REQUIRED_TAG_PREFIXES)


async def _run_doctor(
    gateway_url: str,
    langfuse_host: str,
) -> bool:
    """Run all doctor checks. Returns True if all required checks pass."""
    all_pass = True

    # Check 1: LiteLLM proxy
    proxy_ok, proxy_msg = await _check_proxy(gateway_url)
    symbol = PASS if proxy_ok else FAIL
    typer.echo(f"  Proxy:    {symbol} {proxy_msg}")
    if not proxy_ok:
        all_pass = False

    # Check 2: Langfuse Cloud connectivity
    langfuse_ok, langfuse_msg = await _check_langfuse(langfuse_host)
    symbol = PASS if langfuse_ok else FAIL
    typer.echo(f"  Langfuse: {symbol} {langfuse_msg}")
    if not langfuse_ok:
        all_pass = False

    # Check 3: Six-tag propagation (SDK-09)
    # Requires LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY to be set.
    # Skipped (not a failure) when credentials are absent — check 3 is optional
    # for environments that run `aep doctor` before Langfuse credentials are
    # configured (e.g., CI environments that only need to verify proxy health).
    has_langfuse_creds = bool(
        os.environ.get("LANGFUSE_PUBLIC_KEY")
        and os.environ.get("LANGFUSE_SECRET_KEY")
    )
    if not has_langfuse_creds:
        typer.echo(
            f"  Tags:     {SKIP} Skipped — set LANGFUSE_PUBLIC_KEY + "
            "LANGFUSE_SECRET_KEY to enable tag verification"
        )
    else:
        try:
            typer.echo("  Tags:     Emitting synthetic generation for tag verification...")
            task_id = _emit_synthetic_task()
            typer.echo(f"            Polling Langfuse for trace {task_id} (30s timeout)...")
            tags_ok, missing = await _poll_for_trace_with_tags(task_id)
            if tags_ok:
                typer.echo(f"  Tags:     {PASS} All six tags present in Langfuse trace")
            else:
                typer.echo(
                    f"  Tags:     {FAIL} Missing tags in Langfuse trace: {missing}"
                )
                all_pass = False
        except Exception as e:
            typer.echo(f"  Tags:     {FAIL} Tag check failed: {e}")
            all_pass = False

    return all_pass


def doctor(
    gateway_url: Optional[str] = typer.Option(
        default=None,
        envvar="AEP_GATEWAY_URL",
        help="LiteLLM proxy URL (default: http://localhost:4000 or AEP_GATEWAY_URL env var)",
    ),
    langfuse_host: Optional[str] = typer.Option(
        default=None,
        envvar="LANGFUSE_HOST",
        help="Langfuse host URL (default: https://cloud.langfuse.com or LANGFUSE_HOST env var)",
    ),
):
    """Verify AEP infrastructure: proxy reachability, Langfuse connectivity, and tag propagation.

    Three checks:
      1. LiteLLM proxy /health — is the gateway running?
      2. Langfuse /api/public/health — is Langfuse reachable?
      3. Six-tag propagation — do all six AEP tags appear in Langfuse? (requires credentials)

    Exits 0 if all required checks pass; non-zero if any check fails.

    Start the proxy first: litellm --config services/gateway/proxy_config.yaml --port 4000
    """
    # Resolve defaults from env or AEPConfig
    if gateway_url is None:
        from ae._config import get_config
        cfg = get_config()
        gateway_url = cfg.gateway_url if cfg else os.environ.get("OPENAI_BASE_URL", "http://localhost:4000")

    if langfuse_host is None:
        langfuse_host = os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com")

    typer.echo("aep doctor — checking AEP infrastructure...")
    typer.echo(f"  Gateway:  {gateway_url}")
    typer.echo(f"  Langfuse: {langfuse_host}")
    typer.echo("")

    all_pass = asyncio.run(_run_doctor(gateway_url, langfuse_host))

    typer.echo("")
    if all_pass:
        typer.echo("All checks passed.")
        raise typer.Exit(code=0)
    else:
        typer.echo("One or more checks failed. See errors above.", err=True)
        raise typer.Exit(code=1)
