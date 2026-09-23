"""Cross-domain helpers for the Action-Item Engine endpoints.

Split out of the 1,408-line routers/action_items.py (ADR-0010 Phase 3).
Everything here is used by two or more domains.
"""
from __future__ import annotations

import json
import logging
import os
import uuid

from typing import Any, Optional

import asyncpg
from models.responses import ActionItemRow

# The one place the /action-items prefix is defined.
ACTION_ITEMS_PREFIX = "/action-items"

logger = logging.getLogger(__name__)

def _public_model_name(model: str | None) -> str:
    """Strip the LiteLLM provider prefix so eval replay/judge calls pass the OPA
    model allowlist. Langfuse observations store the resolved deployment name
    (e.g. "azure/gpt-5.6-luna"), but OPA's model_allowed matches the public alias
    exactly ("tier-low"), so the prefixed form is denied with 403.
    """
    if not model:
        return ""
    return model.rsplit("/", 1)[-1]

def _system_text(msgs: list) -> str:
    """Return the system message content from a parsed message list, flattening
    list-form content (OpenAI content parts) into plain text.
    """
    for m in msgs or []:
        if isinstance(m, dict) and m.get("role") == "system":
            content = m.get("content")
            if isinstance(content, list):
                return " ".join(
                    (p.get("text", "") if isinstance(p, dict) else str(p)) for p in content
                )
            return content or ""
    return ""

def _prompt_fingerprint(s: str) -> str:
    """Whitespace-normalized prefix used to decide whether two traces share the
    same system prompt, so a different sub-task under the same feature can't
    contaminate a prompt_compress eval score.
    """
    return " ".join((s or "").split())[:400]

# Behind a TLS-inspecting proxy (e.g. Zscaler) Python's certifi bundle does not
# trust the corporate CA root, so HTTPS calls to the LiteLLM gateway fail with
# CERTIFICATE_VERIFY_FAILED. truststore uses the OS trust store (includes the
# Zscaler root). Falls back to httpx's default verification when unavailable.
try:
    import ssl as _ssl
    import truststore as _truststore
    _GATEWAY_SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:  # pragma: no cover - truststore optional
    _GATEWAY_SSL_VERIFY = True

# AsyncLangfuseAPI (constructed in main.py, injected via get_langfuse) only exposes
# the legacy ingestion.batch() endpoint for writes. Its own SDK docstring says to use
# the OpenTelemetry pipeline instead â€” and empirically, ingestion.batch() returns a
# clean "success" response (id + no errors) while the score never actually persists
# (verified: same trace re-fetched by trace_id afterward shows no aep-eval-* score).
# The Langfuse SDK's create_score() (used by ae-sdk's post_trace_score for every
# real "outcome" score, which DOES reliably persist) is the correct v4 write path.
_LANGFUSE_SDK_CLIENT = None

def _get_langfuse_sdk_client():
    """Lazily construct the full Langfuse SDK client, reused across requests."""
    global _LANGFUSE_SDK_CLIENT
    if _LANGFUSE_SDK_CLIENT is None:
        import httpx as _httpx
        from langfuse import Langfuse as _Langfuse
        _LANGFUSE_SDK_CLIENT = _Langfuse(
            public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
            secret_key=os.environ["LANGFUSE_SECRET_KEY"],
            host=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"),
            httpx_client=_httpx.Client(verify=_GATEWAY_SSL_VERIFY, timeout=30.0),
        )
    return _LANGFUSE_SDK_CLIENT

async def _resolve_project_id(
    pool: asyncpg.Pool,
    project_id: Optional[str | uuid.UUID],
) -> Optional[uuid.UUID]:
    """Resolve project_id string to UUID.

    Accepts a UUID string or a project key like 'demo-agent'.
    Returns None if project_id is None or key is not found.
    """
    if project_id is None:
        return None
    if isinstance(project_id, uuid.UUID):
        return project_id
    try:
        return uuid.UUID(str(project_id))
    except ValueError:
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT id FROM projects WHERE key=$1", project_id)
        if row:
            return row["id"]
        logger.warning("_resolve_project_id: unknown project key=%s", project_id)
        return None

# Read AEP_CONTROL_PLANE_KEY at module level.
# An empty key causes silent 401 from the Control Plane on every apply call.
# PREREQUISITE: Provision a CP API key via POST /api-keys on the Control Plane
# with X-AEP-Master-Key header and set AEP_CONTROL_PLANE_KEY to the returned value
# before starting this service. The apply endpoint will return 500 if this is unset.
_AEP_CONTROL_PLANE_KEY = os.environ.get("AEP_CONTROL_PLANE_KEY", "")

def _parse_jsonb(value: Any) -> Any:
    """Parse jsonb value from asyncpg (may be string or dict)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return {}
    return value or {}

def _row_to_model(row: dict) -> ActionItemRow:
    """Convert asyncpg row dict to ActionItemRow Pydantic model."""
    return ActionItemRow(
        id=row["id"],
        project_id=row.get("project_id"),
        kind=row["kind"],
        scope=_parse_jsonb(row.get("scope")),
        est_savings_usd_yr=row.get("est_savings_usd_yr"),
        quality_risk=row["quality_risk"],
        status=row["status"],
        payload=_parse_jsonb(row.get("payload")),
        created_at=row.get("created_at"),
        resolved_at=row.get("resolved_at"),
    )

def _compute_rationale(kind: str, scope: dict, payload: dict) -> str:
    """Derive human-readable rationale from kind + scope/payload fields."""
    feature = scope.get("feature", "")
    model = scope.get("model", "")
    candidate = payload.get("candidate_model", "")
    ratio = payload.get("compression_ratio", "")
    threshold = payload.get("tail_threshold", "")

    templates: dict[str, str] = {
        "model_downgrade": (
            f"Switch from {model} to {candidate} for '{feature}' calls "
            "to reduce cost per call. Quality eval required before applying."
        ),
        "prompt_compress": (
            f"LLMLingua-2 compression (ratio {ratio}x) can reduce input token "
            f"count for '{feature}' calls with minimal quality loss."
        ),
        "batch_candidate": (
            f"'{feature}' requests are latency-tolerant and eligible for batch "
            "processing, reducing concurrency overhead."
        ),
        "runaway_risk": (
            f"A task in '{feature}' exceeded {threshold}x the P50 cost baseline. "
            "Add a hard-budget guardrail to prevent runaway spend."
        ),
        "governance_gap": (
            f"Spend in '{feature}' is missing cost attribution tags required by "
            "policy. Add ae.team / ae.usecase tags to all calls."
        ),
        "untagged_spend": (
            "API spend detected without project attribution tags. Instrument calls "
            "with ae.project tag to enable cost attribution."
        ),
        "enable_cache": (
            f"Identical prompts in '{feature}' are not being cached. Enabling "
            "semantic caching can eliminate redundant LLM calls."
        ),
        "cache_drift": (
            f"Cache hit rate for '{feature}' has dropped. Review prompt variation "
            "or increase cache TTL to restore savings."
        ),
    }
    return templates.get(kind, f"Rule '{kind}' flagged cost optimization opportunity for '{feature}'.")

def _extract_system_prompt(raw_input: Any) -> Optional[str]:
    """Extract system prompt text from a Langfuse observation input.

    Handles: list of message dicts, dict with 'messages' key, plain string.
    Returns None if no system message found.
    """
    if isinstance(raw_input, str):
        return raw_input if raw_input.strip() else None

    messages: list = []
    if isinstance(raw_input, list):
        messages = raw_input
    elif isinstance(raw_input, dict):
        messages = raw_input.get("messages") or []
        # Some instrumentation stores as {"system": "...", "messages": [...]}
        if not messages and raw_input.get("system"):
            return str(raw_input["system"])

    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, list):
                # Anthropic multi-part content blocks
                return " ".join(
                    part.get("text", "") for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                )
            return str(content)
    return None

