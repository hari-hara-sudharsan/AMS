"""AEP per-feature gateway config hook.

Maintains three in-memory dicts for per-feature opt-in state:
  1. _feature_cache_config       — semantic cache (enable_cache action items)
  2. _feature_compression_config — prompt compression (prompt_compress action items)
  3. _feature_model_override     — model routing override (model_downgrade action items)

Two responsibilities per feature type:
  A. CustomLogger pre-call hook — injects per-request config
  B. FastAPI router — /internal/{cache,compression,model-override}/update endpoints
     called by Control Plane on apply/revert

Startup: loads all three tables from Postgres once so gateway restarts recover
state without Control Plane involvement.

Data flow on apply:
  Control Plane → UPSERT feature_*_settings → POST /internal/*/update
                                             → in-memory dict updated
  Subsequent requests for that feature get the config injected.

Data flow on revert:
  Control Plane → UPDATE enabled=FALSE → POST /internal/*/update (enabled=False)
                                       → key removed from dict
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import sys as _sys
from typing import Optional, Union

# Dual-import guard, layer 1: registering this module object under both
# importable names makes a later `import` of the other name return this same
# module instead of re-executing the file. (Layer 2 — the sys-anchored state
# below — covers loader paths that bypass sys.modules entirely, in which case
# sys.modules.get(__name__) is None and this loop is skipped.)
_this_module = _sys.modules.get(__name__)
if _this_module is not None:
    for _alias in ("hooks.cache_control_hook", "gateway.hooks.cache_control_hook"):
        _sys.modules.setdefault(_alias, _this_module)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Process-global state anchor.
#
# LiteLLM's get_instance_fn loads config callbacks via
# importlib.util.spec_from_file_location(...).loader.exec_module(module)
# WITHOUT registering the module in sys.modules — so this file can be
# executed MULTIPLE times in one process (once per loader call, plus normal
# imports like "hooks.cache_control_hook" / "gateway.hooks.cache_control_hook").
# Module-level globals are therefore NOT singletons: a sys.modules alias
# guard alone cannot help because the loader bypasses sys.modules entirely.
# Proven in prod: /internal/* router wrote to one copy of these dicts while
# the pre-call hook chain read another — every cost lever silently inert.
#
# Fix: anchor ALL mutable state on the `sys` module object itself, which is
# a true per-process singleton no loader can duplicate. Every execution of
# this file — however it was loaded — resolves to the same dicts.
# ---------------------------------------------------------------------------
_STATE_ANCHOR = "_aep_cache_control_state"
_state = getattr(_sys, _STATE_ANCHOR, None)
if _state is None:
    _state = {
        "cache": {},        # "project_key:feature" → {"similarity_threshold": float, "ttl": int}
        "compression": {},  # "project_key:feature" → {"enabled": True}
        "override": {},     # "project_key:feature" → "override_model_name"
        "startup_loaded": False,
        "startup_lock": asyncio.Lock(),
        "bg_task": None,
        "seed_fn": None,    # injected by callbacks.py (register_seed_fn)
    }
    setattr(_sys, _STATE_ANCHOR, _state)

# Module-level aliases (shared BY IDENTITY across all copies of this module).
# NOTE: keys use the project *key* (e.g. "retail-banking") — the value of the
# ae.project tag — never the project UUID.
_feature_cache_config: dict[str, dict] = _state["cache"]
_feature_compression_config: dict[str, dict] = _state["compression"]
_feature_model_override: dict[str, str] = _state["override"]

# Sentinel value "route:quality" was written by the RETIRED smart_routing
# action-item apply path (ADR-0009; rule disabled 2026-07-10 — team no longer
# uses the lever). The sentinel is now a guarded NO-OP: stale rows in
# feature_model_overrides must never be treated as a literal model name, and
# they no longer opt requests into quality routing.
_ROUTE_QUALITY_SENTINEL = "route:quality"


def register_seed_fn(fn) -> None:
    """Called by callbacks.py at import time to expose seed_system_compression.

    Direct injection instead of importing "callbacks" by name: LiteLLM loads
    config callbacks via a file loader that does NOT register modules in
    sys.modules, so a late `import callbacks` from the /internal endpoint
    fails (proven in prod: "No module named 'callbacks'"). The pointer lives
    in the sys-anchored state so ALL copies of this module see it.
    """
    _state["seed_fn"] = fn

# Startup load: 3 attempts, exponential backoff between them (1s / 2s / 4s).
_STARTUP_BACKOFFS = (1.0, 2.0, 4.0)
# Background recovery loop base interval (seconds); jittered per iteration.
_BG_RETRY_INTERVAL = 60.0


def normalize_tags(metadata) -> dict:
    """Normalize request tags into a flat dict.

    Tags may arrive as a list of "key:value" strings (LiteLLM/Langfuse wire
    format) or as a plain dict — handle both. Anything else yields {}.
    """
    if not isinstance(metadata, dict):
        return {}
    raw = metadata.get("tags", {})
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        tags: dict = {}
        for tag in raw:
            if isinstance(tag, str) and ":" in tag:
                k, v = tag.split(":", 1)
                tags[k] = v
        return tags
    return {}


def _merge_fill(target: dict, loaded: dict) -> int:
    """Merge ``loaded`` into ``target`` WITHOUT overwriting existing keys.

    Returns the number of keys newly added.

    MERGE-NOT-OVERWRITE RATIONALE (do not "fix" this to a full replace):
      Control Plane is LiteLLM-first (D-01/D-02) — on apply/revert it pushes the
      change to the gateway's /internal/*/update endpoint FIRST (updating these
      in-memory dicts), and only THEN writes Postgres. That DB write can lag or
      fail outright (Control Plane returns X-AEP-Warn: postgres-sync-failed).
      Therefore a reload from Postgres may read STALER rows than what CP already
      pushed into memory. To avoid clobbering newer CP-pushed state with stale DB
      rows, a reload only FILLS keys that are absent — it never deletes or
      overwrites an entry that is already present in memory. At cold start the
      dicts are empty, so fill == full load; after a recovery the live pushes win.
    """
    added = 0
    for key, value in loaded.items():
        if key not in target:
            target[key] = value
            added += 1
    return added


async def _attempt_load() -> bool:
    """Single attempt to load per-feature configs from Postgres and MERGE them in.

    Opens a short-lived asyncpg connection, queries all three tables, closes.
    Merges (fill-missing-only) into the in-memory dicts — see _merge_fill.

    Returns True if the load completed (or was intentionally skipped because
    DATABASE_URL is unset); returns False if the Postgres connection/read failed
    so the caller can retry.
    """
    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url:
        logger.warning("cache_control_hook: DATABASE_URL not set — startup load skipped")
        return True

    # Strip the ENTIRE query string, not just "?ssl=require": deployed URLs are
    # Prisma-style (e.g. "?sslmode=require&connection_limit=10&pool_timeout=60")
    # and asyncpg chokes on the extra params (naive .replace left
    # "&connection_limit=..." glued to the database name). Honor ssl/sslmode
    # from the query string; drop everything else.
    from urllib.parse import urlsplit, parse_qs

    parts = urlsplit(db_url)
    qs = parse_qs(parts.query)
    ssl_val = (qs.get("ssl") or qs.get("sslmode") or [""])[0].lower()
    ssl: bool = ssl_val in ("require", "true", "1", "prefer", "verify-ca", "verify-full")
    db_url = parts._replace(query="").geturl()

    try:
        import asyncpg
        conn = await asyncpg.connect(db_url, ssl=ssl or None)
    except Exception as exc:
        logger.warning("cache_control_hook: Postgres connect failed: %s", exc)
        return False

    try:
        # 1. Feature cache settings
        # JOIN projects: hooks look up by tags["ae.project"] (project *key*),
        # so dict keys must be "<project-key>:<feature>", not UUID-based.
        cache_rows = await conn.fetch(
            "SELECT COALESCE(p.key, s.project_id::text) AS project_key, "
            "s.feature, s.similarity_threshold, s.ttl "
            "FROM feature_cache_settings s "
            "LEFT JOIN projects p ON p.id = s.project_id "
            "WHERE s.enabled = TRUE"
        )
        loaded_cache: dict[str, dict] = {}
        for row in cache_rows:
            key = f"{row['project_key']}:{row['feature']}"
            loaded_cache[key] = {
                "similarity_threshold": float(row["similarity_threshold"] or 0.92),
                "ttl": int(row["ttl"] or 3600),
            }
        added_cache = _merge_fill(_feature_cache_config, loaded_cache)
        logger.info(
            "cache_control_hook: merged %d/%d cache feature(s) (fill-missing-only)",
            added_cache, len(loaded_cache),
        )

        # 2. Feature compression settings (table may not exist yet — ignore if missing)
        try:
            comp_rows = await conn.fetch(
                "SELECT COALESCE(p.key, s.project_id::text) AS project_key, s.feature "
                "FROM feature_compression_settings s "
                "LEFT JOIN projects p ON p.id = s.project_id "
                "WHERE s.enabled = TRUE"
            )
            loaded_comp: dict[str, dict] = {}
            for row in comp_rows:
                key = f"{row['project_key']}:{row['feature']}"
                loaded_comp[key] = {"enabled": True}
            added_comp = _merge_fill(_feature_compression_config, loaded_comp)
            logger.info(
                "cache_control_hook: merged %d/%d compression feature(s) (fill-missing-only)",
                added_comp, len(loaded_comp),
            )
        except Exception as exc:
            logger.warning("cache_control_hook: feature_compression_settings load failed: %s", exc)

        # 3. Feature model overrides (table may not exist yet — ignore if missing)
        try:
            override_rows = await conn.fetch(
                "SELECT COALESCE(p.key, s.project_id::text) AS project_key, "
                "s.feature, s.override_model "
                "FROM feature_model_overrides s "
                "LEFT JOIN projects p ON p.id = s.project_id "
                "WHERE s.enabled = TRUE"
            )
            loaded_overrides: dict[str, str] = {}
            for row in override_rows:
                key = f"{row['project_key']}:{row['feature']}"
                loaded_overrides[key] = row["override_model"]
            added_ovr = _merge_fill(_feature_model_override, loaded_overrides)
            logger.info(
                "cache_control_hook: merged %d/%d model override(s) (fill-missing-only)",
                added_ovr, len(loaded_overrides),
            )
        except Exception as exc:
            logger.warning("cache_control_hook: feature_model_overrides load failed: %s", exc)

        return True
    except Exception as exc:
        logger.warning("cache_control_hook: Postgres read failed: %s", exc)
        return False
    finally:
        try:
            await conn.close()
        except Exception:  # noqa: BLE001
            pass


async def _background_retry_loop() -> None:
    """Keep retrying _attempt_load() every ~60s (jittered) until one succeeds.

    Started only after all startup attempts fail. On the first successful load it
    logs a loud recovery line and stops. The merge semantics (fill-missing-only)
    guarantee any Control Plane pushes that arrived while Postgres was down are
    preserved and not clobbered by the recovered DB rows.
    """
    while True:
        await asyncio.sleep(_BG_RETRY_INTERVAL + random.uniform(0.0, 10.0))
        try:
            ok = await _attempt_load()
        except Exception as exc:  # noqa: BLE001
            logger.warning("cache_control_hook: background retry attempt errored: %s", exc)
            ok = False
        if ok:
            logger.warning(
                "AEP cache_control: Postgres config load RECOVERED — overrides refreshed "
                "from DB (merge-only; live Control Plane pushes preserved)"
            )
            return


def _ensure_background_retry() -> None:
    """Schedule the background recovery loop exactly once.

    Guards against double-start: if a task is already running we no-op. Called
    from _load_from_postgres under the startup lock, so concurrent hook
    invocations cannot race to spawn duplicate loops.
    """
    task = _state["bg_task"]
    if task is not None and not task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.error(
            "AEP cache_control: no running event loop — cannot schedule background "
            "config recovery; overrides will stay EMPTY until a Control Plane push"
        )
        return
    _state["bg_task"] = loop.create_task(_background_retry_loop())
    logger.warning(
        "cache_control_hook: scheduled background Postgres config recovery loop (~%ds interval)",
        int(_BG_RETRY_INTERVAL),
    )


async def _load_from_postgres() -> None:
    """Load per-feature configs from Postgres with retries + background recovery.

    Cold-start resilience: tries _attempt_load() up to 3 times with exponential
    backoff (1s / 2s / 4s). On success, marks startup done. If all attempts fail
    (e.g. a DB blip during a restart), logs a loud, greppable ERROR and schedules
    a background loop that keeps retrying until Postgres recovers — otherwise the
    dicts would stay EMPTY until the next Control Plane push, silently
    deactivating every applied optimization.
    """
    for attempt in range(1, 4):
        if await _attempt_load():
            _state["startup_loaded"] = True
            return
        backoff = _STARTUP_BACKOFFS[attempt - 1]
        logger.warning(
            "cache_control_hook: startup config load attempt %d/3 failed; retrying in %.0fs",
            attempt, backoff,
        )
        await asyncio.sleep(backoff)

    logger.error(
        "AEP cache_control: Postgres config load FAILED — running with EMPTY overrides; "
        "starting background recovery loop"
    )
    _state["startup_loaded"] = True
    _ensure_background_retry()


try:
    from litellm.integrations.custom_logger import CustomLogger as _CustomLogger
    _LITELLM_AVAILABLE = True
except ImportError:
    logger.warning("cache_control_hook: litellm not installed; hook is a no-op stub")
    _CustomLogger = object  # type: ignore[assignment,misc]
    _LITELLM_AVAILABLE = False


class AEPCacheControlLogger(_CustomLogger):
    """Pre-call hook that scopes LiteLLM semantic cache to opted-in (project, feature) pairs.

    For enrolled features: injects per-feature similarity_threshold and ttl.
    For unenrolled features: injects no-cache/no-store to bypass the global cache.
    """

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        # LiteLLM's proxy passes the route type ("acompletion") for chat
        # completions; the sync SDK path passes "completion". Accept both.
        if call_type not in ("completion", "acompletion"):
            return data

        if not _state["startup_loaded"]:
            async with _state["startup_lock"]:
                if not _state["startup_loaded"]:
                    await _load_from_postgres()

        metadata = data.get("metadata") or {}
        tags = normalize_tags(metadata)

        project = tags.get("ae.project", "")
        feature = tags.get("ae.feature", "")

        key = f"{project}:{feature}"
        cfg = _feature_cache_config.get(key)

        if cfg:
            # Feature explicitly enrolled — apply per-feature threshold and TTL.
            data["cache"] = {
                "similarity_threshold": cfg["similarity_threshold"],
                "ttl": cfg["ttl"],
            }
            logger.debug(
                "cache_control_hook: CACHE ENROLLED project=%s feature=%s threshold=%.2f ttl=%d",
                project, feature, cfg["similarity_threshold"], cfg["ttl"],
            )
        else:
            # Feature not enrolled — deny cache. Cache is opt-in only; features
            # must be registered via the enable_cache action item flow before
            # semantic caching is activated for them.
            data["cache"] = {"no-cache": True, "no-store": True}
            logger.debug(
                "cache_control_hook: NO-CACHE project=%s feature=%s (not enrolled)",
                project, feature,
            )

        return data


class AEPModelOverrideLogger(_CustomLogger):
    """Pre-call hook that overrides the model for features with an active model_downgrade.

    Runs after the cache hook and before the compression hook so that the
    correct (downgraded) model name is visible to downstream routing logic.
    Only activates for features that have had a model_downgrade action item applied.
    """

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        # LiteLLM's proxy passes the route type ("acompletion") for chat
        # completions; the sync SDK path passes "completion". Accept both.
        if call_type not in ("completion", "acompletion"):
            return data

        if not _state["startup_loaded"]:
            async with _state["startup_lock"]:
                if not _state["startup_loaded"]:
                    await _load_from_postgres()

        metadata = data.get("metadata") or {}
        tags = normalize_tags(metadata)
        project = tags.get("ae.project", "")
        feature = tags.get("ae.feature", "")

        key = f"{project}:{feature}"
        override = _feature_model_override.get(key)
        if override == _ROUTE_QUALITY_SENTINEL:
            # RETIRED smart_routing sentinel (ADR-0009): the lever is no longer
            # used. Deliberate NO-OP — a stale "route:quality" row must never be
            # pinned as a literal model name, and no quality opt-in is set.
            logger.info(
                "model_override_hook: ignoring retired route:quality sentinel for "
                "project=%s feature=%s (smart_routing lever retired)",
                project, feature,
            )
        elif override:
            data["model"] = override
            logger.info(
                "model_override_hook: OVERRIDING model for project=%s feature=%s → %s",
                project, feature, override,
            )

        return data


# Module-level instances referenced by proxy_config.yaml
aep_cache_control_logger = AEPCacheControlLogger()
aep_model_override_logger = AEPModelOverrideLogger()


# ---------------------------------------------------------------------------
# Internal FastAPI router — /internal/{cache,compression,model-override}/update
# Mounted via general_settings.custom_router in proxy_config.yaml.
# Called by Control Plane on apply/revert to push changes into in-memory dicts.
# ---------------------------------------------------------------------------
try:
    from fastapi import APIRouter
    from pydantic import BaseModel

    router = APIRouter()

    class CacheUpdateRequest(BaseModel):
        project: str
        feature: str
        enabled: bool
        similarity_threshold: float = 0.92
        ttl: int = 3600

    class CompressionUpdateRequest(BaseModel):
        project: str
        feature: str
        enabled: bool
        # Optional cache pre-warm: the eval-time compressed system prompt.
        # When present (CP sends them on apply), the gateway seeds its
        # compression cache so the first production request doesn't have to
        # call the compressor at all.
        original_text: str = ""
        compressed_text: str = ""
        compressed_tokens: int = 0
        ratio: float = 0.5

    class ModelOverrideUpdateRequest(BaseModel):
        project: str
        feature: str
        enabled: bool
        override_model: str = ""

    @router.post("/internal/cache/update")
    async def update_feature_cache(body: CacheUpdateRequest) -> dict:
        """Update the in-memory feature cache config. Called by Control Plane on apply/revert."""
        key = f"{body.project}:{body.feature}"
        if body.enabled:
            _feature_cache_config[key] = {
                "similarity_threshold": body.similarity_threshold,
                "ttl": body.ttl,
            }
            logger.info(
                "cache_control_hook: CACHE ENABLED project=%s feature=%s threshold=%.2f ttl=%d",
                body.project, body.feature, body.similarity_threshold, body.ttl,
            )
        else:
            _feature_cache_config.pop(key, None)
            logger.info("cache_control_hook: CACHE DISABLED project=%s feature=%s", body.project, body.feature)
        return {"ok": True, "key": key, "enabled": body.enabled}

    @router.post("/internal/compression/update")
    async def update_feature_compression(body: CompressionUpdateRequest) -> dict:
        """Update the in-memory feature compression config. Called by Control Plane on apply/revert."""
        key = f"{body.project}:{body.feature}"
        seeded = False
        if body.enabled:
            _feature_compression_config[key] = {"enabled": True}
            logger.info("cache_control_hook: COMPRESSION ENABLED project=%s feature=%s", body.project, body.feature)
            # Pre-warm the compression cache with the eval-time compressed
            # prompt (if CP sent it) so the first request is a cache hit.
            if body.original_text and body.compressed_text:
                try:
                    _seed = _state["seed_fn"]
                    if _seed is None:
                        # Fallback: callbacks module may be importable by name
                        # (local dev / tests); never rely on this in the proxy.
                        _cb = _sys.modules.get("callbacks") or _sys.modules.get("gateway.callbacks")
                        if _cb is None:
                            import callbacks as _cb  # type: ignore[no-redef]
                        _seed = _cb.seed_system_compression
                    seeded = await _seed(
                        body.feature,
                        body.original_text,
                        body.compressed_text,
                        compressed_tokens=body.compressed_tokens,
                        ratio=body.ratio,
                    )
                except Exception as exc:
                    logger.warning("cache_control_hook: compression cache seed failed: %s", exc)
        else:
            _feature_compression_config.pop(key, None)
            logger.info("cache_control_hook: COMPRESSION DISABLED project=%s feature=%s", body.project, body.feature)
        return {"ok": True, "key": key, "enabled": body.enabled, "seeded": seeded}

    @router.post("/internal/model-override/update")
    async def update_feature_model_override(body: ModelOverrideUpdateRequest) -> dict:
        """Update the in-memory feature model override. Called by Control Plane on apply/revert."""
        key = f"{body.project}:{body.feature}"
        if body.enabled and body.override_model:
            _feature_model_override[key] = body.override_model
            logger.info(
                "cache_control_hook: MODEL OVERRIDE ENABLED project=%s feature=%s model=%s",
                body.project, body.feature, body.override_model,
            )
        else:
            _feature_model_override.pop(key, None)
            logger.info("cache_control_hook: MODEL OVERRIDE DISABLED project=%s feature=%s", body.project, body.feature)
        return {"ok": True, "key": key, "enabled": body.enabled}

except ImportError:
    logger.warning("cache_control_hook: fastapi not available; internal endpoints not registered")
    router = None  # type: ignore[assignment]


def mount_internal_router() -> None:
    """Mount the /internal/* router on the LiteLLM proxy app.

    general_settings.custom_router is NOT honored by upstream litellm.load_config
    (no handler), so the router never mounted -> /internal/* returned 404. This is
    invoked via LITELLM_WORKER_STARTUP_HOOKS=gateway.hooks.cache_control_hook:mount_internal_router
    at proxy startup, which is the supported extension point, and includes the
    APIRouter on the running app so Control Plane apply/revert pushes resolve.
    """
    if router is None:
        logger.warning("cache_control_hook: router unavailable; cannot mount internal routes")
        return
    try:
        from litellm.proxy.proxy_server import app
        app.include_router(router)
        logger.info("cache_control_hook: mounted /internal/* router on proxy app")
    except Exception as exc:  # noqa: BLE001
        logger.warning("cache_control_hook: failed to mount internal router: %s", exc)
