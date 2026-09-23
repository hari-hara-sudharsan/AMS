"""Scoped feature-settings writer — shared by the action-item apply path and the
manual Settings toggles.

WHY THIS MODULE EXISTS
----------------------
Both paths must do the same two things, in the same order, with the same scoping:

  1. upsert ``feature_{cache,compression}_settings`` in Postgres (per project+feature)
  2. push the change to the gateway's in-memory dict via ``/internal/*/update``

``routers/action_items.py`` already did this correctly inside ``_apply_enable_cache`` /
``_apply_enable_compression``. ``routers/cache.py`` and ``routers/compression.py`` did
NOT: they pushed an untargeted LiteLLM ``/model/update`` with no project or feature, so
a single operator's manual toggle changed behaviour for every tenant, and nothing was
ever written to Postgres (the settings tables are keyed ``(project_id, feature)``, which
the request schema had no fields for).

Extracted here so there is exactly one implementation. The action-item callers keep
owning their own status/history transitions — this module deliberately does NOT touch
``action_items``.

GATEWAY KEYING: the gateway keys its dicts by ``tags["ae.project"]``, which carries the
project KEY (e.g. "retail-banking"), never the UUID. Pushing the UUID makes the setting
silently inert, so every push resolves the key first.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

DEFAULT_SIMILARITY_THRESHOLD = 0.92
DEFAULT_TTL_SECONDS = 3600


async def resolve_project_key(session: AsyncSession, project_id: uuid.UUID | None) -> str:
    """Resolve projects.key for gateway in-memory pushes.

    Falls back to the UUID string only when the project row is missing, so the push
    still succeeds rather than raising on a half-registered project.
    """
    if project_id is None:
        return ""
    try:
        result = await session.execute(
            text("SELECT key FROM projects WHERE id = :p"), {"p": project_id}
        )
        key = result.scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 - lookup must not break the caller
        logger.warning("resolve_project_key: lookup failed for %s: %s", project_id, exc)
        key = None
    if isinstance(key, str) and key:
        return key
    return str(project_id)


async def upsert_cache_settings(
    session: AsyncSession,
    project_id: uuid.UUID,
    feature: str,
    enabled: bool,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ttl: int = DEFAULT_TTL_SECONDS,
) -> None:
    """Upsert feature_cache_settings for one (project, feature). Does not commit."""
    await session.execute(
        text("""
            INSERT INTO feature_cache_settings (project_id, feature, enabled, similarity_threshold, ttl)
            VALUES (:p, :f, :enabled, :threshold, :ttl)
            ON CONFLICT (project_id, feature)
            DO UPDATE SET enabled = :enabled, similarity_threshold = :threshold, ttl = :ttl
        """),
        {
            "p": project_id, "f": feature, "enabled": enabled,
            "threshold": similarity_threshold, "ttl": ttl,
        },
    )


async def upsert_compression_settings(
    session: AsyncSession,
    project_id: uuid.UUID,
    feature: str,
    enabled: bool,
    prompt_hash: Optional[str] = None,
) -> None:
    """Upsert feature_compression_settings for one (project, feature). Does not commit."""
    await session.execute(
        text("""
            INSERT INTO feature_compression_settings (project_id, feature, enabled, prompt_hash)
            VALUES (:p, :f, :enabled, :ph)
            ON CONFLICT (project_id, feature)
            DO UPDATE SET enabled = :enabled,
                          prompt_hash = COALESCE(:ph, feature_compression_settings.prompt_hash)
        """),
        {"p": project_id, "f": feature, "enabled": enabled, "ph": prompt_hash},
    )


async def push_to_gateway(
    litellm_client: httpx.AsyncClient,
    endpoint: str,
    body: dict[str, Any],
) -> bool:
    """POST a scoped settings change to the gateway's /internal/* endpoint.

    Non-fatal by design: the gateway rebuilds its in-memory dicts from Postgres on
    restart (``cache_control_hook._load_from_postgres``), so Postgres is the source of
    truth and a failed push self-heals. Returns True on success.
    """
    try:
        await litellm_client.post(endpoint, json=body)
        logger.info("push_to_gateway: ok endpoint=%s body=%s", endpoint, body)
        return True
    except Exception as exc:  # noqa: BLE001 - see docstring
        logger.warning(
            "push_to_gateway: failed endpoint=%s (recovers from Postgres on restart): %s",
            endpoint, exc,
        )
        return False


async def read_feature_settings(session: AsyncSession, project_id: uuid.UUID) -> dict[str, Any]:
    """Return every feature_* setting for one project, scoped by project_id.

    RLS is inert (migration 0011), so the project_id filter here is the ONLY thing
    preventing cross-tenant reads. Do not remove it.
    """
    cache_rows = (await session.execute(
        text("""
            SELECT feature, enabled, similarity_threshold, ttl
            FROM feature_cache_settings WHERE project_id = :p ORDER BY feature
        """),
        {"p": project_id},
    )).mappings().all()

    compression_rows = (await session.execute(
        text("""
            SELECT feature, enabled, prompt_hash
            FROM feature_compression_settings WHERE project_id = :p ORDER BY feature
        """),
        {"p": project_id},
    )).mappings().all()

    override_rows = (await session.execute(
        text("""
            SELECT feature, override_model, enabled
            FROM feature_model_overrides WHERE project_id = :p ORDER BY feature
        """),
        {"p": project_id},
    )).mappings().all()

    return {
        "project_id": str(project_id),
        "cache": [dict(r) for r in cache_rows],
        "compression": [dict(r) for r in compression_rows],
        "model_overrides": [dict(r) for r in override_rows],
    }
