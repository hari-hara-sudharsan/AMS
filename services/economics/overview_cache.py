"""Shared Valkey/Redis L2 read-through cache for overview snapshots.

This module sits BEHIND the in-process (L1) overview cache in read_model.py so
that every economics worker shares one warm cache instead of each paying its own
Postgres round-trip after a cold start. It is strictly non-breaking:

- If no Valkey/Redis URL is configured, or the ``redis`` import fails, the module
  is DISABLED and every operation is a no-op (get -> None, set/invalidate ->
  silent). Behaviour is then EXACTLY the in-process-only cache of today.
- EVERY redis call is wrapped in try/except; on ANY error we log at debug and
  degrade. A Valkey outage MUST NOT surface to callers.

Envelope stored under key ``aep:overview:{project_key}:{window_label}``::

    {"payload": <dict>, "computed_at": <iso|null>, "source_watermark": <iso|null>}

The client is a lazily-initialised async singleton reusing the gateway's env
vars (``REDIS_URL``/``VALKEY_URL`` or ``REDIS_HOST``/``REDIS_PORT``/
``REDIS_PASSWORD``) for connection-config consistency across services.
"""
from __future__ import annotations

import json
import logging
import os
import random
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

# TTL mirrors the L1 in-process TTL so the two layers expire on the same clock.
OVERVIEW_CACHE_TTL_SECONDS = int(float(os.environ.get("OVERVIEW_CACHE_TTL_SECONDS", "300")))
# Random jitter added to each key's EX so a fleet-wide sync does not create a
# synchronized expiry stampede back onto Postgres.
TTL_JITTER_SECONDS = int(os.environ.get("ECONOMICS_VALKEY_TTL_JITTER_SECONDS", "60"))

_KEY_PREFIX = "aep:overview"

# Sentinel: singleton not yet initialised. ``None`` is a valid "disabled" value
# so we need a distinct sentinel to distinguish "not built yet" from "no client".
_UNSET = object()
_client: Any = _UNSET


def _resolve_url() -> str | None:
    """Resolve a redis/valkey connection URL from the environment.

    Reuses the gateway's convention (REDIS_URL). Also accepts VALKEY_URL and a
    host/port/password triple. Returns None when nothing is configured, which
    keeps the module DISABLED by default (non-breaking).
    """
    url = os.environ.get("REDIS_URL") or os.environ.get("VALKEY_URL")
    if url:
        return url
    host = os.environ.get("REDIS_HOST") or os.environ.get("VALKEY_HOST")
    if host:
        port = os.environ.get("REDIS_PORT") or os.environ.get("VALKEY_PORT") or "6379"
        password = os.environ.get("REDIS_PASSWORD") or os.environ.get("VALKEY_PASSWORD")
        auth = f":{password}@" if password else ""
        return f"redis://{auth}{host}:{port}/0"
    return None


def _enabled_from_env() -> bool:
    """Whether the layer is enabled. Defaults to presence of a configured URL.

    ``ECONOMICS_VALKEY_ENABLED`` can force-enable/disable explicitly.
    """
    override = os.environ.get("ECONOMICS_VALKEY_ENABLED")
    if override is not None:
        return override.strip().lower() in {"1", "true", "yes", "on"}
    return _resolve_url() is not None


def _get_client() -> Any:
    """Return the lazily-built async redis client, or None when disabled.

    Any failure to import redis or build the client leaves the module disabled.
    """
    global _client
    if _client is not _UNSET:
        return _client

    if not _enabled_from_env():
        _client = None
        return _client

    url = _resolve_url()
    if not url:
        _client = None
        return _client

    try:
        import redis.asyncio as redis_asyncio

        _client = redis_asyncio.from_url(url, decode_responses=True)
        logger.info("overview_cache: Valkey L2 cache initialized")
    except Exception as exc:  # pragma: no cover - import/connection edge
        logger.debug("overview_cache: Valkey unavailable (%s); L2 disabled", exc)
        _client = None
    return _client


def set_client(client: Any) -> None:
    """Inject a client (or None) directly. Primarily for tests.

    Passing ``None`` disables the layer; passing a mock enables it.
    """
    global _client
    _client = client


def reset_client() -> None:
    """Reset the singleton so the next call re-resolves from the environment."""
    global _client
    _client = _UNSET


def enabled() -> bool:
    """True when a Valkey/Redis client is available and the layer is active."""
    return _get_client() is not None


def _key(project_key: str, window_label: str) -> str:
    return f"{_KEY_PREFIX}:{project_key}:{window_label}"


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


async def get(project_key: str, window_label: str):
    """Read the cached envelope.

    Returns ``(payload, computed_at, source_watermark)`` on hit, else ``None``
    (miss, disabled, or any error). Never raises.
    """
    client = _get_client()
    if client is None:
        return None
    try:
        raw = await client.get(_key(project_key, window_label))
        if not raw:
            return None
        envelope = json.loads(raw)
        payload = envelope.get("payload")
        if payload is None:
            return None
        computed_at = _parse_dt(envelope.get("computed_at"))
        source_watermark = _parse_dt(envelope.get("source_watermark"))
        return payload, computed_at, source_watermark
    except Exception as exc:
        logger.debug("overview_cache.get degraded (%s)", exc)
        return None


async def set(
    project_key: str,
    window_label: str,
    payload: dict[str, Any],
    computed_at: Any = None,
    source_watermark: Any = None,
) -> None:
    """Write the envelope with a jittered TTL. Silent on any error."""
    client = _get_client()
    if client is None:
        return
    try:
        envelope = json.dumps(
            {
                "payload": payload,
                "computed_at": _iso(computed_at),
                "source_watermark": _iso(source_watermark),
            }
        )
        ttl = OVERVIEW_CACHE_TTL_SECONDS + random.randint(0, max(0, TTL_JITTER_SECONDS))
        await client.set(_key(project_key, window_label), envelope, ex=ttl)
    except Exception as exc:
        logger.debug("overview_cache.set degraded (%s)", exc)


async def invalidate(project_key: str, window_label: str) -> None:
    """Delete the cached key. Silent on any error."""
    client = _get_client()
    if client is None:
        return
    try:
        await client.delete(_key(project_key, window_label))
    except Exception as exc:
        logger.debug("overview_cache.invalidate degraded (%s)", exc)
