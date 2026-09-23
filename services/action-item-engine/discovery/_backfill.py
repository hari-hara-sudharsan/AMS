"""Langfuse tag backfill for agent discovery (ADR-0014).

Langfuse's ingestion API is an UPSERT: posting a ``trace-create`` event with
an existing trace id updates only the fields present in the body. We send
ONLY ``id`` + merged ``tags`` (existing ∪ inferred) so no other trace field
is touched, giving historical no-SDK traces full six-tag attribution.

Uses raw httpx (basic auth public/secret key) — the SDK-v4 score-write caveat
does not apply here (that gotcha is specific to scores); trace upserts are the
documented ingestion path. Batched and capped per run; fail-open.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)

try:
    import ssl as _ssl
    import truststore as _truststore
    _SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:
    _SSL_VERIFY = True

_BATCH_SIZE = 50
# Hard cap on trace upserts per discovery run — protects the Langfuse write
# quota if a window unexpectedly contains thousands of untagged traces.
_MAX_UPSERTS_PER_RUN = 500


def merge_tags(existing: list, inferred: dict) -> list[str]:
    """Union existing list-form tags with inferred ``{"ae.k": "v"}`` tags.

    Existing tag KEYS win (first-writer-wins, same rule as every stamping
    layer) — EXCEPT when the existing value is the literal ``unknown``: that
    is the gateway's first-contact fallback stamp, not a real identity, so it
    must never block the inferred value. The stale ``k:unknown`` entry is
    dropped when replaced (Langfuse trace tags are a flat list — keeping both
    would leave two values for one key and the read-model picks the first).
    """
    existing_strs = [t for t in existing if isinstance(t, str)]
    existing_keys = {
        t.split(":", 1)[0]
        for t in existing_strs
        if ":" in t and t.split(":", 1)[1] != "unknown"
    }
    additions = [
        f"{k}:{v}" for k, v in inferred.items()
        if v and k not in existing_keys
    ]
    added_keys = {a.split(":", 1)[0] for a in additions}
    kept = [
        t for t in existing_strs
        if not (
            ":" in t
            and t.split(":", 1)[1] == "unknown"
            and t.split(":", 1)[0] in added_keys
        )
    ]
    return kept + additions


def replace_tags(existing: list, new_tags: dict) -> list[str]:
    """FORCE-replace: new_tags win over existing entries with the same key.

    Used by the rename/review flow (needs_backfill) — the operator's values are
    authoritative, so unlike merge_tags the existing values do NOT win. Tags
    with keys not present in new_tags pass through untouched.
    """
    kept = [
        t for t in existing
        if isinstance(t, str)
        and not (":" in t and t.split(":", 1)[0] in new_tags)
    ]
    return kept + [f"{k}:{v}" for k, v in new_tags.items() if v]


async def backfill_trace_tags(updates: list[dict]) -> int:
    """Upsert merged tags onto existing Langfuse traces.

    ``updates``: [{"trace_id": ..., "tags": [merged list-form tags]}, ...].
    Returns the number of traces successfully submitted. Fail-open: transport
    errors log and stop; the next run re-detects the still-untagged traces.
    """
    host = os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com").rstrip("/")
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY", "")
    if not (public_key and secret_key):
        logger.warning("discovery backfill: Langfuse keys missing — skipping")
        return 0

    updates = updates[:_MAX_UPSERTS_PER_RUN]
    submitted = 0
    try:
        async with httpx.AsyncClient(
            base_url=host, timeout=30.0, verify=_SSL_VERIFY,
            auth=(public_key, secret_key),
        ) as client:
            for start in range(0, len(updates), _BATCH_SIZE):
                chunk = updates[start:start + _BATCH_SIZE]
                now_iso = datetime.now(timezone.utc).isoformat()
                events = [
                    {
                        "id": str(uuid.uuid4()),
                        "timestamp": now_iso,
                        "type": "trace-create",
                        # Body carries ONLY id + tags: ingestion upsert leaves
                        # every field not present here untouched.
                        "body": {"id": u["trace_id"], "tags": u["tags"]},
                    }
                    for u in chunk
                ]
                resp = await client.post("/api/public/ingestion", json={"batch": events})
                # 207 = partial success (per-event errors listed in body).
                if resp.status_code not in (200, 201, 207):
                    logger.warning(
                        "discovery backfill: ingestion HTTP %d — stopping this run",
                        resp.status_code,
                    )
                    break
                submitted += len(chunk)
    except Exception as exc:
        logger.warning("discovery backfill: transport error (fail-open): %r", exc)
    if submitted:
        logger.info("discovery backfill: upserted tags onto %d traces", submitted)
    return submitted
