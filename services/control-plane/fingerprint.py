"""System-prompt fingerprinting for agent discovery — Control Plane copy.

PARITY CONTRACT: ``normalize_system_prompt()`` and ``fingerprint_system_prompt()``
MUST stay byte-for-byte equivalent to ALL THREE copies:
  - ``services/action-item-engine/discovery/_fingerprint.py``  (AIE job)
  - ``services/gateway/hooks/discovery_stamp_hook.py``          (gateway stamp hook)
  - THIS FILE                                                    (CP register endpoint)

All three sides hash the same normalized text or the gateway's real-time stamping
never matches the mapping produced by the AIE discovery job, and manual
registrations via POST /discovery/register will not align with those mappings.

When updating normalization logic, update ALL THREE copies atomically and update
the parity test vector in services/control-plane/tests/unit/test_discovery_endpoints.py.
"""
from __future__ import annotations

import hashlib
import re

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
