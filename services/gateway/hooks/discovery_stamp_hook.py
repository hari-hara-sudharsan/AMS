"""AEP discovery-stamp hook (ADR-0014) — real-time tagging for no-SDK traffic.

Stamps the six ``ae.*`` tags onto live requests by matching the request's
normalized-system-prompt fingerprint against the ``discovered_agents`` mapping
built by the AIE agent-discovery job. The mapping is pulled from Control Plane
(GET /discovery/fingerprints, master-key auth) into an in-memory dict and
refreshed at most every ``AEP_DISCOVERY_SYNC_SECONDS`` (default 60) —
NO remote call ever happens on the request hot path.

When Control Plane is unreachable (e.g. the deployed gateway runs outside the
VNet that hosts CP), the refresh falls back to reading ``discovered_agents``
directly from Postgres over the gateway's existing DATABASE_URL — the same
DB→in-memory L1 pattern as cache_control_hook. This is a read-only SELECT and
does not violate the "Control Plane is the sole config WRITER" invariant.
Disable with ``AEP_DISCOVERY_DB_FALLBACK=false``. A lazy startup seed (under
lock, first hook invocation) loads the mapping before the first request is
stamped, so first-contact traffic isn't fallback-stamped for the initial sync
interval.

Runs FIRST in the callback chain. OPA is currently DISABLED (manager
decision, 2026-07-30) — required-tags enforcement was the original reason
this had to run before it, so no-SDK traffic could be stamped before policy
evaluation. If OPA is re-enabled, keep this hook first for the same reason.

Tag semantics: setdefault only — SDK/caller-supplied tags always win ("first
writer wins", same rule as the SDK layer and the callbacks.py fallback layer).
Tags created from scratch use LIST form ("k:v" strings) because LiteLLM only
promotes list-form tags to Langfuse trace tags and SpendLogs request_tags.

Fail-open (ADR-0006): CP unreachable → keep serving the stale map; unknown
fingerprint / promptless call → stamp a PARTIAL fallback identity (ae.project
from key alias else "default", ae.environment only — team/feature/usecase/
agent_name are left unset, not "unknown", now that OPA no longer requires
them to be present) so first-contact no-SDK traffic is discoverable via its
capture signals without fabricating attribution data — set
AEP_DISCOVERY_FALLBACK_STAMP=false to skip even this partial stamp; any error
→ log at debug and return data unchanged. NEVER blocks, NEVER raises.

State is anchored on the sys module (see cache_control_hook.py: LiteLLM's
get_instance_fn executes callback files multiple times per process without
sys.modules registration, so module globals are NOT singletons).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import sys as _sys
import time
from typing import Optional, Union

import httpx

# Dual-import guard, layer 1 (see cache_control_hook.py for rationale).
_this_module = _sys.modules.get(__name__)
if _this_module is not None:
    for _alias in ("hooks.discovery_stamp_hook", "gateway.hooks.discovery_stamp_hook"):
        _sys.modules.setdefault(_alias, _this_module)

logger = logging.getLogger(__name__)

# Process-global state anchor (layer 2 — true per-process singleton).
_STATE_ANCHOR = "_aep_discovery_stamp_state"
_state = getattr(_sys, _STATE_ANCHOR, None)
if _state is None:
    _state = {
        "mapping": {},        # fingerprint → {"ae.project": ..., ...}
        "last_sync": 0.0,     # monotonic seconds of last successful/attempted sync
        "sync_task": None,    # in-flight refresh task (dedup guard)
        "source": None,       # "cp" | "db" — where the current mapping came from
        "seeded": False,      # startup seed completed (success or give-up)
        "seed_lock": asyncio.Lock(),
    }
    setattr(_sys, _STATE_ANCHOR, _state)

_STAMPABLE_KEYS = (
    "ae.project",
    "ae.environment",
    "ae.team",
    "ae.feature",
    "ae.usecase",
    "ae.agent_name",
)

# ---------------------------------------------------------------------------
# Fingerprinting.
# PARITY CONTRACT: normalize_system_prompt() below MUST stay byte-for-byte
# equivalent to services/action-item-engine/discovery/_fingerprint.py —
# both sides hash the same normalized text or the mapping never matches.
# ---------------------------------------------------------------------------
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


def _extract_system_prompt(messages: list) -> Optional[str]:
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                )
            return str(content) if content else None
    return None


# ---------------------------------------------------------------------------
# Mapping sync (off the hot path).
# ---------------------------------------------------------------------------
def _sync_interval() -> float:
    try:
        return float(os.environ.get("AEP_DISCOVERY_SYNC_SECONDS", "60"))
    except ValueError:
        return 60.0


async def _fetch_mapping_from_cp() -> Optional[dict]:
    """Fetch the active fingerprint→tags mapping from Control Plane.

    Returns the mapping dict on success, None on any failure (caller decides
    the fallback).
    """
    cp_url = os.environ.get("CONTROL_PLANE_URL", "http://localhost:8003")
    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    try:
        async with httpx.AsyncClient(base_url=cp_url, timeout=5.0) as client:
            resp = await client.get(
                "/discovery/fingerprints",
                headers={"X-AEP-Master-Key": master_key},
            )
            resp.raise_for_status()
            entries = resp.json()
        return {
            e["fingerprint"]: e.get("tags") or {}
            for e in entries
            if isinstance(e, dict) and e.get("fingerprint")
        }
    except Exception as exc:
        logger.debug("discovery_stamp: CP mapping fetch failed: %s", exc)
        return None


def _db_fallback_enabled() -> bool:
    raw = os.environ.get("AEP_DISCOVERY_DB_FALLBACK", "true")
    return raw.strip().lower() not in ("0", "false", "no", "")


async def _fetch_mapping_from_db() -> Optional[dict]:
    """Direct-Postgres fallback: read discovered_agents over DATABASE_URL.

    Same DB→L1 pattern as cache_control_hook._attempt_load — short-lived
    asyncpg connection, full query string stripped (deployed URLs carry
    Prisma-style params asyncpg chokes on), ssl/sslmode honored. Read-only:
    Control Plane remains the sole config WRITER. Returns None on any failure.
    """
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        return None
    from urllib.parse import urlsplit, parse_qs

    parts = urlsplit(db_url)
    qs = parse_qs(parts.query)
    ssl_val = (qs.get("ssl") or qs.get("sslmode") or [""])[0].lower()
    ssl = ssl_val in ("require", "true", "1", "prefer", "verify-ca", "verify-full")
    db_url = parts._replace(query="").geturl().replace(
        "postgresql+asyncpg://", "postgresql://"
    )
    conn = None
    try:
        import asyncpg
        conn = await asyncpg.connect(db_url, ssl=ssl or None, timeout=10.0)
        rows = await conn.fetch(
            "SELECT fingerprint, tags FROM discovered_agents WHERE status = 'active'"
        )
        mapping: dict = {}
        for row in rows:
            tags = row["tags"]
            if isinstance(tags, str):  # asyncpg returns jsonb as str without codec
                try:
                    tags = json.loads(tags)
                except ValueError:
                    continue
            if row["fingerprint"] and isinstance(tags, dict):
                mapping[row["fingerprint"]] = tags
        return mapping
    except Exception as exc:
        logger.debug("discovery_stamp: DB mapping fallback failed: %s", exc)
        return None
    finally:
        if conn is not None:
            try:
                await conn.close()
            except Exception:  # noqa: BLE001
                pass


async def _refresh_mapping() -> None:
    """Refresh the fingerprint→tags mapping: CP primary, direct-Postgres fallback.

    Replace-on-success: the discovery job only ever adds/updates rows (soft
    retire via status), so a fresh successful payload is authoritative. When
    both sources fail the stale map is kept (fail-open).
    """
    try:
        mapping = await _fetch_mapping_from_cp()
        source = "cp"
        if mapping is None and _db_fallback_enabled():
            mapping = await _fetch_mapping_from_db()
            source = "db"
        if mapping is None:
            logger.debug("discovery_stamp: mapping refresh failed (keeping stale)")
            return
        _state["mapping"] = mapping
        if _state["source"] != source:
            logger.info(
                "discovery_stamp: mapping source is now %r (%d fingerprints)",
                source, len(mapping),
            )
        _state["source"] = source
        logger.debug(
            "discovery_stamp: mapping refreshed from %s (%d fingerprints)",
            source, len(mapping),
        )
    finally:
        _state["sync_task"] = None


def _maybe_schedule_sync() -> None:
    now = time.monotonic()
    if now - _state["last_sync"] < _sync_interval():
        return
    if _state["sync_task"] is not None and not _state["sync_task"].done():
        return
    _state["last_sync"] = now
    try:
        _state["sync_task"] = asyncio.ensure_future(_refresh_mapping())
    except RuntimeError:  # no running loop (unit tests, sync contexts)
        _state["sync_task"] = None


async def _ensure_seeded() -> None:
    """One-time blocking seed on the first hook invocation.

    Without this the first ``_sync_interval()`` seconds of traffic after a
    (re)start would be fallback-stamped ("unknown") because the periodic
    refresh is fire-and-forget. Single attempt (CP → DB); on failure we mark
    seeded anyway and let the periodic sync recover — never retry-loop on the
    request path.
    """
    if _state["seeded"]:
        return
    async with _state["seed_lock"]:
        if _state["seeded"]:
            return
        _state["seeded"] = True
        _state["last_sync"] = time.monotonic()
        await _refresh_mapping()
        if _state["mapping"]:
            logger.info(
                "discovery_stamp: startup seed loaded %d fingerprints from %s",
                len(_state["mapping"]), _state["source"],
            )
        else:
            logger.warning(
                "discovery_stamp: startup seed found no mapping (CP+DB unavailable "
                "or table empty) — first-contact traffic gets fallback stamps until "
                "the periodic sync recovers"
            )


# ---------------------------------------------------------------------------
# Fallback identity (first-contact bootstrap).
#
# OPA is disabled (manager decision, 2026-07-30) — required-tags enforcement
# was the only reason this used to stamp team/feature/usecase/agent_name =
# "unknown" (so OPA's tags_compliant rule wouldn't 403 the call). With OPA out
# of the callback chain, traffic flows regardless, so we no longer fabricate
# those four values: a never-seen no-SDK call gets ONLY ae.project and
# ae.environment stamped here, and shows up as genuinely untagged in
# Attribution/Tag Compliance until discovery (below) or manual registration
# assigns the real identity via untagged_spend / governance_gap rules + the
# dashboard registration banner.
#
# If OPA is ever re-enabled, this fallback must go back to stamping all six
# keys (see git history) or first-contact no-SDK traffic will be denied
# outright and never produce the traces discovery needs (chicken-and-egg) —
# AEP_DISCOVERY_FALLBACK_STAMP=false already exists for that strict-denial
# posture instead.
# ---------------------------------------------------------------------------
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _fallback_enabled() -> bool:
    raw = os.environ.get("AEP_DISCOVERY_FALLBACK_STAMP", "true")
    return raw.strip().lower() not in ("0", "false", "no", "")


def _fallback_entry(user_api_key_dict) -> dict:
    alias = getattr(user_api_key_dict, "key_alias", None)
    project = _SLUG_RE.sub("-", str(alias).lower()).strip("-") if alias else "default"
    return {
        "ae.project": project or "default",
        "ae.environment": os.environ.get("AEP_ENV", "unknown"),
    }


# ---------------------------------------------------------------------------
# Hook.
# ---------------------------------------------------------------------------
try:
    from litellm.integrations.custom_logger import CustomLogger as _CustomLogger
except ImportError:
    _CustomLogger = object  # type: ignore[assignment,misc]


class AEPDiscoveryStampLogger(_CustomLogger):
    """Stamps discovered six-tag identities onto no-SDK requests pre-OPA.

    Unknown fingerprints get a partial fallback identity (ae.project +
    ae.environment only; see _fallback_entry) so first-contact traffic is
    still discoverable via its capture signals. Setdefault semantics
    throughout — SDK/caller tags win.
    """

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        if call_type not in ("completion", "acompletion"):
            return data

        try:
            await _ensure_seeded()
            _maybe_schedule_sync()

            entry: Optional[dict] = None
            messages = data.get("messages", [])
            system_prompt = (
                _extract_system_prompt(messages) if isinstance(messages, list) else None
            )
            if system_prompt and _state["mapping"]:
                entry = _state["mapping"].get(fingerprint_system_prompt(system_prompt))
            if not entry:
                if not _fallback_enabled():
                    return data
                entry = _fallback_entry(user_api_key_dict)

            metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
            raw_tags = metadata.get("tags")
            if isinstance(raw_tags, list):
                # Preserve LIST wire form (only list-form reaches Langfuse tags).
                # "unknown" is NOT a writer: a fallback-stamped "k:unknown" tag
                # (e.g. injected upstream or replayed by a retrying client) must
                # not block the real discovered value — drop it and restamp.
                existing = {
                    t.split(":", 1)[0]
                    for t in raw_tags
                    if isinstance(t, str) and ":" in t
                    and t.split(":", 1)[1] != "unknown"
                }
                additions = [
                    f"{k}:{entry[k]}"
                    for k in _STAMPABLE_KEYS
                    if k in entry and entry[k] and k not in existing
                ]
                if additions:
                    added_keys = {a.split(":", 1)[0] for a in additions}
                    kept = [
                        t for t in raw_tags
                        if not (
                            isinstance(t, str)
                            and ":" in t
                            and t.split(":", 1)[1] == "unknown"
                            and t.split(":", 1)[0] in added_keys
                        )
                    ]
                    metadata["tags"] = kept + additions
            else:
                tags = dict(raw_tags) if isinstance(raw_tags, dict) else {}
                for k in _STAMPABLE_KEYS:
                    if k in entry and entry[k]:
                        if tags.get(k) == "unknown":  # unknown is not a writer
                            tags[k] = entry[k]
                        else:
                            tags.setdefault(k, entry[k])
                if isinstance(raw_tags, dict):
                    # Preserve the caller's dict wire form (same rule as hook 6).
                    metadata["tags"] = tags
                else:
                    # No tags key at all (typical bare no-SDK call): create LIST
                    # form — LiteLLM promotes ONLY list-form tags to Langfuse
                    # trace tags / SpendLogs request_tags. Dict-form here made
                    # first-contact traces land in Langfuse with zero ae.* tags
                    # (proven live 2026-07-20: 4 of 5 demo agents lost their
                    # project/capture signals and fragmented into synthetic
                    # per-fingerprint projects).
                    metadata["tags"] = [f"{k}:{v}" for k, v in tags.items()]

            # tags_dict mirror for OPA / policy hooks (same shape the SDK sends).
            tags_dict = metadata.get("tags_dict")
            if not isinstance(tags_dict, dict):
                tags_dict = {}
            for k in _STAMPABLE_KEYS:
                if k in entry and entry[k]:
                    if tags_dict.get(k) == "unknown":  # unknown is not a writer
                        tags_dict[k] = entry[k]
                    else:
                        tags_dict.setdefault(k, entry[k])
            metadata["tags_dict"] = tags_dict

            data["metadata"] = metadata
        except Exception as exc:
            logger.debug("discovery_stamp: error (%s) -- continuing untouched", exc)
        return data


aep_discovery_stamp_logger = AEPDiscoveryStampLogger()
