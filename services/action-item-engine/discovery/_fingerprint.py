"""System-prompt fingerprinting for agent discovery.

PARITY CONTRACT: ``normalize_system_prompt()`` MUST stay byte-for-byte
equivalent to ``services/gateway/hooks/discovery_stamp_hook.py`` — both sides
hash the same normalized text or the gateway's real-time stamping never
matches the mapping this job produces.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

_WS_RE = re.compile(r"\s+")
_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_ISO_DT_RE = re.compile(r"\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?")


def normalize_system_prompt(text: str) -> str:
    """Lowercase, strip volatile tokens (UUIDs, dates), collapse whitespace."""
    text = text.lower()
    text = _UUID_RE.sub("<uuid>", text)
    text = _ISO_DT_RE.sub("<dt>", text)
    return _WS_RE.sub(" ", text).strip()


def fingerprint_system_prompt(text: str) -> str:
    return hashlib.sha256(normalize_system_prompt(text).encode("utf-8")).hexdigest()


def _messages_from(value: Any) -> Optional[list]:
    """Best-effort extraction of a chat-messages list from a trace input shape."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return None
    if isinstance(value, dict):
        msgs = value.get("messages")
        return msgs if isinstance(msgs, list) else None
    if isinstance(value, list):
        return value
    return None


def extract_system_prompt_from_trace(trace: Any) -> Optional[str]:
    """Pull the system message out of a Langfuse trace's input (tolerant).

    LiteLLM's langfuse callback stores the request body (or its messages) on
    ``trace.input``; shapes vary by version — accept dict-with-messages, a raw
    messages list, or JSON strings of either.
    """
    messages = _messages_from(getattr(trace, "input", None))
    if not messages:
        return None
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                ) or None
            return str(content) if content else None
    return None


def first_user_message_from_trace(trace: Any) -> Optional[str]:
    """Fallback signal for usecase inference when heuristics need user text."""
    messages = _messages_from(getattr(trace, "input", None))
    if not messages:
        return None
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                ) or None
    return None
