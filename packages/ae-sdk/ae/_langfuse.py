"""Langfuse v4 client wrapper for AEP SDK.

CRITICAL: This uses the Langfuse v4 Python SDK (langfuse==4.x), NOT v3.
v4 was released with breaking API changes:
  - Entry point: get_client() — NOT the v3 class constructor
  - Score posting: create_score() — NOT post_score()
  - Flush: .flush() method unchanged
  - Observation: start_observation(as_type=...) — NOT start_span()/start_generation()

Any v3 API usage will raise AttributeError at runtime.
See: RESEARCH.md §Pitfall 1 and §State of the Art table.
"""

from __future__ import annotations

import logging
import os

from langfuse import get_client, Langfuse

logger = logging.getLogger(__name__)

_TRUE_VALUES = {"1", "true", "yes", "y", "on", "sync", "immediate"}
_FALSE_VALUES = {"0", "false", "no", "n", "off"}

_langfuse_initialized = False


def _ensure_langfuse_client() -> None:
    """Initialize the Langfuse singleton with custom httpx client if needed.

    When AEP_LANGFUSE_SSL_VERIFY=false, passes httpx.Client(verify=False) so
    the Langfuse SDK can reach Langfuse Cloud through corporate proxies or on
    machines where the CA bundle doesn't include the remote certificate chain.
    Must be called after ae.init() has set the LANGFUSE_* env vars.
    """
    global _langfuse_initialized
    if _langfuse_initialized:
        return
    ssl_verify_raw = os.environ.get("AEP_LANGFUSE_SSL_VERIFY", "true").lower().strip()
    if ssl_verify_raw in _FALSE_VALUES:
        import httpx
        Langfuse(
            public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
            secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
            host=os.environ.get("LANGFUSE_HOST") or os.environ.get("LANGFUSE_BASE_URL"),
            httpx_client=httpx.Client(verify=False),
        )
    _langfuse_initialized = True


def get_langfuse_client():
    """Return the Langfuse v4 singleton client.

    Uses get_client() — the v4 entry point that reads LANGFUSE_PUBLIC_KEY,
    LANGFUSE_SECRET_KEY, and LANGFUSE_HOST from environment variables.

    The singleton is initialized on first call. ae.init() sets the env vars
    before any SDK function calls this, ensuring correct credentials.
    Call _ensure_langfuse_client() first when SSL override is needed.

    DO NOT use the v3 class constructor (langfuse.Langfuse) — removed in v4.
    """
    _ensure_langfuse_client()
    return get_client()


def post_trace_score(
    task_id: str,
    status: str,
    score: float | None,
    score_name: str = "outcome",
    flush: bool | None = None,
) -> None:
    """Post a score to a Langfuse trace keyed by task_id.

    Used by:
    - ae.outcome(task_id, status, score) — out-of-band signal (SDK-08)
    - TaskContext.set_outcome(status, score) — inline signal (SDK-06)

    Args:
        task_id: The AEP task_id, which equals the Langfuse trace_id (D-09).
        status: Business outcome label (e.g., "success", "failure", "partial").
        score: Numeric quality score [0.0, 1.0]. None defaults to 0.0.
        score_name: Langfuse score name. Defaults to "outcome".
        flush: When True, flush the Langfuse client before returning. When None,
            reads AEP_LANGFUSE_SCORE_FLUSH. Defaults to no flush so request paths
            do not wait on Langfuse Cloud delivery.

    Note on timing: create_score() works even if the trace hasn't ingested yet
    (Langfuse processes scores asynchronously). Call ae.flush() or pass
    flush=True before short-lived scripts exit when synchronous delivery matters.
    """
    client = get_langfuse_client()
    client.create_score(
        trace_id=task_id,
        name=score_name,
        value=score if score is not None else 0.0,
        data_type="NUMERIC",
        comment=status,
    )
    if _should_flush(flush):
        client.flush()


def _should_flush(flush: bool | None) -> bool:
    if flush is not None:
        return flush
    return os.environ.get("AEP_LANGFUSE_SCORE_FLUSH", "").lower().strip() in _TRUE_VALUES


def flush_langfuse() -> None:
    """Flush the Langfuse client explicitly for short-lived scripts/tests."""
    client = get_langfuse_client()
    client.flush()
