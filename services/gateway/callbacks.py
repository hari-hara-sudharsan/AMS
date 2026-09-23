"""AEP LiteLLM pre-call hook -- OPT-03 online compression path.

Implements LiteLLM CustomLogger.async_pre_call_hook to compress messages
before the provider call when the per-route compression flag is enabled
via Control Plane POST /compression/toggle.

Activation conditions (D-08) -- BOTH must be True:
  1. call_type in ("completion", "acompletion") (guard against embedding/rerank calls)
  2. litellm_params.aep_compress_enabled == True (pushed by CP /compression/toggle)
  3. litellm_params.aep_eval_cleared == True (set by CP only when Langfuse eval
     scores have passed the quality threshold -- non-negotiable per CLAUDE.md:
     no cost lever ships without quality guardrail)

When any condition fails: hook is a strict no-op, data passes through unmodified.

System prompt compression strategy:
  - Compressed once per unique (feature, system_prompt_content) pair.
  - L1: module-level dict (in-process, zero latency on warm hit).
  - L2: Redis with no TTL (persists across gateway restarts; content-hash key
    means a changed system prompt automatically misses and recompresses).
  - Compressed system prompt replaces the system message on every call.

User prompt compression strategy:
  - Compressed per-call only when estimated token count > USER_COMPRESS_TOKEN_THRESHOLD.
  - Skipped silently for short user messages (below threshold).
  - Redis cache with 7-day TTL for repeated identical user prompts.

Timeout: 2.0s for compressor sidecar (user), 5.0s for system prompt (one-time cost).
On timeout or any error, call proceeds with original uncompressed messages.

COMPRESSOR_URL: read from env var (default http://compressor:8004).
"""
from __future__ import annotations

import hashlib
import inspect
import logging
import os
import re
from types import SimpleNamespace
from typing import Any, Literal, Optional, Union

import httpx

logger = logging.getLogger(__name__)

# B9: when the iteration-guardrail counter store errors, default fail-OPEN
# (a cache blip must not block all traffic) but log at ERROR; set
# AEP_GUARDRAIL_FAIL_CLOSED=true to block the call when the cap can't be enforced.
_GUARDRAIL_FAIL_CLOSED = os.environ.get("AEP_GUARDRAIL_FAIL_CLOSED", "false").lower() in {"1", "true", "yes"}
_COMPRESSOR_URL = os.environ.get("COMPRESSOR_URL", "http://compressor:8004")
# Compression timeouts (seconds), env-overridable. The system prompt is a
# ONE-TIME cost per unique prompt (result cached in-process + Redis forever),
# so it can afford a generous ceiling: LLMLingua-2 takes ~14s for a 15K-char
# manual on the deployed sidecar — the previous hard-coded 5s timed out every
# attempt, and because the failure is fail-open the prompt shipped uncompressed
# on every single request while never populating the cache.
_COMPRESS_TIMEOUT = float(os.environ.get("AEP_COMPRESS_TIMEOUT", "2.0"))          # user prompt (per-call)
_SYS_COMPRESS_TIMEOUT = float(os.environ.get("AEP_SYS_COMPRESS_TIMEOUT", "30.0"))  # system prompt (one-time)
_DEFAULT_COMPRESS_RATIO = 0.5

# Compress user messages only when estimated token count exceeds this.
# Chars/4 heuristic aligns with COMPRESSION_TOKEN_THRESHOLD in compression_eligibility.py.
_USER_COMPRESS_TOKEN_THRESHOLD = int(
    os.environ.get("USER_COMPRESS_TOKEN_THRESHOLD", "2000")
)

# Slugify a key_alias into an ae.project value — same pattern as
# discovery_stamp_hook._SLUG_RE — so a distinguishable no-SDK caller gets its
# own project bucket instead of collapsing into the excluded "default" project.
_SLUG_RE = re.compile(r"[^a-z0-9]+")

# ---------------------------------------------------------------------------
# Process-global state anchor. LiteLLM's get_instance_fn loads config callback
# modules via spec_from_file_location(...).exec_module WITHOUT sys.modules
# registration, so this file can execute multiple times per process and
# module-level globals are NOT singletons (see cache_control_hook for the
# full incident writeup). Anchor mutable compression state on the `sys`
# module object — a true per-process singleton — so every copy shares it.
# ---------------------------------------------------------------------------
import sys as _sys_mod

_CB_STATE_ANCHOR = "_aep_callbacks_state"
_cb_state = getattr(_sys_mod, _CB_STATE_ANCHOR, None)
if _cb_state is None:
    _cb_state = {
        "sys_prompt_l1": {},      # {cache_key -> compressed_text}
        "compression_cache": None,  # Redis CompressionCache instance
    }
    setattr(_sys_mod, _CB_STATE_ANCHOR, _cb_state)

# L1 in-process cache for system prompt compressions (shared BY IDENTITY
# across all loader copies of this module).
_sys_prompt_l1: dict[str, str] = _cb_state["sys_prompt_l1"]


async def seed_system_compression(
    feature: str,
    original_text: str,
    compressed_text: str,
    compressed_tokens: int = 0,
    ratio: float = 0.5,
) -> bool:
    """Pre-warm the system-prompt compression cache (L1 + Redis).

    Called by the /internal/compression/update endpoint when Control Plane
    applies a prompt_compress action item: the eval pipeline already produced
    (and quality-scored) a compressed version of the feature's system prompt,
    so seed it here instead of discarding it — the first production request
    then hits the cache instantly rather than paying the compressor call.

    Keyed identically to the runtime path (feature + sha256 of the ORIGINAL
    prompt), so if the live prompt has drifted since eval, the seed simply
    never matches and the runtime compressor path takes over.
    """
    if not original_text or not compressed_text:
        return False
    digest = hashlib.sha256(original_text.encode("utf-8")).hexdigest()
    cache_key = f"aep:sys-compression:{feature}:{digest}"
    _sys_prompt_l1[cache_key] = compressed_text
    if _cb_state["compression_cache"] is not None:
        try:
            await _cb_state["compression_cache"].set_system(
                feature, original_text,
                compressed_tokens=compressed_tokens,
                ratio=ratio,
                compressed_text=compressed_text,
            )
        except Exception as exc:
            logger.warning("seed_system_compression: Redis seed failed (%s); L1 seeded", exc)
    logger.info(
        "seed_system_compression: seeded feature=%s original_chars=%d compressed_chars=%d",
        feature, len(original_text), len(compressed_text),
    )
    return True


# Bind to the hook-state module at import time (both directions):
#   * register seed_system_compression so the /internal/compression/update
#     endpoint can pre-warm the cache without importing "callbacks" by name
#     (LiteLLM's config loader does not put this module in sys.modules).
#   * keep a direct reference to the hook module for the request path, so
#     the per-feature flag lookup can't fail on import either.
try:
    from hooks import cache_control_hook as _cch  # type: ignore[import-not-found]
except ImportError:
    try:
        from gateway.hooks import cache_control_hook as _cch  # type: ignore[no-redef]
    except ImportError:
        _cch = None
if _cch is not None:
    try:
        _cch.register_seed_fn(seed_system_compression)
    except Exception:  # pragma: no cover — older hook module without the API
        pass

# ---------------------------------------------------------------------------
# Base class: use LiteLLM CustomLogger when available; plain object otherwise.
# ---------------------------------------------------------------------------
try:
    from litellm.integrations.custom_logger import CustomLogger as _CustomLogger
    from litellm.proxy._types import UserAPIKeyAuth as _UserAPIKeyAuth
    from litellm.caching import DualCache as _DualCache

    _LITELLM_AVAILABLE = True
except ImportError:
    logger.warning("gateway/callbacks.py: litellm not installed; hook is a no-op stub in production")
    _CustomLogger = object  # type: ignore[assignment,misc]
    _UserAPIKeyAuth = object  # type: ignore[assignment]
    _DualCache = object  # type: ignore[assignment]
    _LITELLM_AVAILABLE = False

try:
    from litellm.exceptions import PermissionDeniedError as _PermissionDeniedError
except ImportError:
    class _PermissionDeniedError(Exception):  # type: ignore[no-redef]
        def __init__(self, message="", model="", llm_provider="", **_):
            super().__init__(message)


def _estimate_tokens(text: str) -> int:
    """Rough token count estimate using chars/4 heuristic."""
    return len(text) // 4


def _parse_tags(raw_tags: Any) -> dict:
    """Normalize metadata.tags into a dict, accepting BOTH wire forms.

    The SDK (D-09, ae/_baggage.py) sends tags as a LIST of "k:v" strings —
    the only form LiteLLM's langfuse callback promotes to trace tags and
    copies into SpendLogs request_tags. Older integrations send a dict.
    Before 2026-07-10 this hook never ran on proxied traffic (call_type
    guard bug), so its dict-only assumption was latent; once activated it
    DESTROYED the SDK's list tags, wiping cost attribution platform-wide.
    """
    if isinstance(raw_tags, dict):
        return dict(raw_tags)
    if isinstance(raw_tags, list):
        parsed: dict = {}
        for item in raw_tags:
            if isinstance(item, str) and ":" in item:
                key, value = item.split(":", 1)
                parsed[key] = value
        return parsed
    return {}


def _extract_feature(litellm_params: dict) -> str:
    """Extract feature name from litellm_params metadata.

    Falls back to the ae.feature tag (list or dict wire form) — production
    traffic carries tags, not aep_feature, and the compression cache key must
    match what CP seeds via /internal/compression/update (real feature name).
    """
    metadata = litellm_params.get("metadata") or {}
    explicit = metadata.get("aep_feature") or litellm_params.get("aep_feature")
    if explicit:
        return explicit
    tags = _parse_tags(metadata.get("tags"))
    return tags.get("ae.feature") or "unknown"


class AEPCompressionLogger(_CustomLogger):
    """LiteLLM CustomLogger that compresses messages via LLMLingua-2 sidecar.

    Registered via litellm_settings.callbacks in proxy_config.yaml.

    D-08 dual-condition activation:
      - aep_compress_enabled: feature flag set by CP /compression/toggle
      - aep_eval_cleared: quality gate set by CP after Langfuse eval scores pass
    Both must be True; either False is a strict no-op.

    System prompt:
      Compressed once per unique content, stored in L1 dict + Redis (no-expiry).
      Applied on every subsequent call at near-zero cost.

    User prompt:
      Compressed per-call when estimated tokens > USER_COMPRESS_TOKEN_THRESHOLD.
      Cached in Redis with 7-day TTL.
    """

    def __init__(self):
        self.cache = None
        self.cache_hit_count = 0
        self.cache_miss_count = 0
        self._client = None
        self._client_key = None
        self._try_init_cache()

    def _try_init_cache(self):
        if _cb_state["compression_cache"] is not None:
            self.cache = _cb_state["compression_cache"]
            return

        try:
            import redis.asyncio
            redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
            redis_client = redis.asyncio.from_url(redis_url)
            try:
                from gateway.routers.compression_cache import CompressionCache
            except ImportError:
                from .routers.compression_cache import CompressionCache
            self.cache = CompressionCache(redis_client)
            _cb_state["compression_cache"] = self.cache
            logger.info("compression_logger: Redis cache initialized at %s", redis_url)
        except Exception as exc:
            logger.warning(
                "compression_logger: Redis cache unavailable (%s); continuing without cache", exc
            )
            self.cache = None

    async def _compress(self, text: str, timeout: float) -> dict | None:
        """Call the compressor sidecar. Returns parsed JSON or None on failure."""
        compressor_url = os.environ.get("COMPRESSOR_URL", _COMPRESSOR_URL)
        try:
            client = self._get_client(compressor_url, timeout)
            resp = await client.post(
                "/compress",
                json={"text": text, "target_ratio": _DEFAULT_COMPRESS_RATIO},
            )
            status_result = resp.raise_for_status()
            if inspect.isawaitable(status_result):
                await status_result
            result = resp.json()
            if inspect.isawaitable(result):
                result = await result
            return result
        except httpx.TimeoutException:
            logger.warning("aep_hook: compressor timeout (%.1fs) -- skipping", timeout)
            return None
        except Exception as exc:
            logger.warning("aep_hook: compressor unavailable (%s) -- skipping", exc)
            return None

    async def _apply_system_compression(
        self, messages: list[dict], feature: str
    ) -> tuple[list[dict], dict]:
        """Compress the system message if present.

        Returns (updated_messages, metadata_dict). metadata_dict is empty if
        no system message found or compression failed.
        """
        sys_idx = next(
            (i for i, m in enumerate(messages) if m.get("role") == "system"), None
        )
        if sys_idx is None:
            return messages, {}

        sys_content = messages[sys_idx].get("content", "")
        if not sys_content or not sys_content.strip():
            return messages, {}

        # Derive cache key for L1 and L2 lookups (inline to avoid relative import issues)
        digest = hashlib.sha256(sys_content.encode("utf-8")).hexdigest()
        cache_key = f"aep:sys-compression:{feature}:{digest}"

        # L1: in-process dict
        if cache_key in _sys_prompt_l1:
            compressed_text = _sys_prompt_l1[cache_key]
            updated = list(messages)
            updated[sys_idx] = {**updated[sys_idx], "content": compressed_text}
            logger.debug("aep_hook: sys-prompt L1 hit feature=%s", feature)
            return updated, {"aep_sys_compression_cache_hit": True}

        # L2: Redis (no-expiry keys)
        if self.cache:
            cached = await self.cache.get_system(feature, sys_content)
            if cached:
                _sys_prompt_l1[cache_key] = cached.compressed_text
                updated = list(messages)
                updated[sys_idx] = {**updated[sys_idx], "content": cached.compressed_text}
                logger.debug("aep_hook: sys-prompt Redis hit feature=%s", feature)
                return updated, {
                    "aep_sys_compression_ratio": cached.ratio,
                    "aep_sys_compression_tokens_saved": 0,  # tokens_saved not tracked on cache hit
                    "aep_sys_compression_cache_hit": True,
                }

        # Full miss — compress now (5s timeout; this is a one-time cost)
        result = await self._compress(sys_content, _SYS_COMPRESS_TIMEOUT)
        if not result:
            return messages, {}

        compressed_text = result.get("compressed_text", "")
        if not compressed_text:
            return messages, {}

        original_tokens = result.get("original_tokens", 0)
        compressed_tokens = result.get("compressed_tokens", 0)
        ratio = result.get("ratio_achieved", _DEFAULT_COMPRESS_RATIO)

        # Store in L1 and L2
        _sys_prompt_l1[cache_key] = compressed_text
        if self.cache:
            await self.cache.set_system(
                feature, sys_content,
                compressed_tokens=compressed_tokens,
                ratio=ratio,
                compressed_text=compressed_text,
            )

        updated = list(messages)
        updated[sys_idx] = {**updated[sys_idx], "content": compressed_text}
        logger.info(
            "aep_hook: sys-prompt compressed feature=%s original_tokens=%d compressed_tokens=%d ratio=%.2f",
            feature, original_tokens, compressed_tokens, ratio,
        )
        return updated, {
            "aep_sys_compression_ratio": ratio,
            "aep_sys_compression_tokens_saved": original_tokens - compressed_tokens,
            "aep_sys_compression_original_tokens": original_tokens,
            "aep_sys_compression_cache_hit": False,
        }

    async def _apply_user_compression(
        self, messages: list[dict]
    ) -> tuple[list[dict], dict]:
        """Compress the last user message if it exceeds the token threshold.

        Returns (updated_messages, metadata_dict). metadata_dict is empty if
        skipped (below threshold) or compression failed.
        """
        # Find last user message
        user_idx = next(
            (i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"),
            None,
        )
        if user_idx is None:
            return messages, {}

        user_content = messages[user_idx].get("content", "")
        if not isinstance(user_content, str) or not user_content.strip():
            return messages, {}

        # Threshold gate — skip small messages
        estimated_tokens = _estimate_tokens(user_content)
        if estimated_tokens <= _USER_COMPRESS_TOKEN_THRESHOLD:
            logger.debug(
                "aep_hook: user-prompt below threshold (%d <= %d tokens est.) -- skipping",
                estimated_tokens, _USER_COMPRESS_TOKEN_THRESHOLD,
            )
            return messages, {"aep_user_compression_skipped": True}

        # Redis cache check
        if self.cache:
            cached = await self.cache.get(user_content)
            if cached:
                self.cache_hit_count += 1
                updated = list(messages)
                updated[user_idx] = {**updated[user_idx], "content": cached.compressed_text}
                return updated, {
                    "aep_compression_ratio": cached.ratio,
                    "aep_compression_tokens_saved": 0,
                    "aep_compression_cache_hit": True,
                }

        self.cache_miss_count += 1
        result = await self._compress(user_content, _COMPRESS_TIMEOUT)
        if not result:
            return messages, {}

        compressed_text = result.get("compressed_text", "")
        if not compressed_text:
            return messages, {}

        original_tokens = result.get("original_tokens", 0)
        compressed_tokens = result.get("compressed_tokens", 0)
        ratio = result.get("ratio_achieved", _DEFAULT_COMPRESS_RATIO)

        if self.cache:
            try:
                await self.cache.set(
                    user_content,
                    compressed_tokens=compressed_tokens,
                    ratio=ratio,
                    compressed_text=compressed_text,
                )
            except TypeError:
                await self.cache.set(
                    user_content,
                    SimpleNamespace(
                        compressed_text=compressed_text,
                        ratio=ratio,
                        compressed_tokens=compressed_tokens,
                    ),
                )

        updated = list(messages)
        updated[user_idx] = {**updated[user_idx], "content": compressed_text}
        logger.info(
            "aep_hook: user-prompt compressed original_tokens=%d compressed_tokens=%d ratio=%.2f",
            original_tokens, compressed_tokens, ratio,
        )
        return updated, {
            "aep_compression_ratio": ratio,
            "aep_compression_tokens_saved": original_tokens - compressed_tokens,
            "aep_compression_original_tokens": original_tokens,
            "aep_compression_cache_hit": False,
        }

    def _get_client(self, compressor_url: str, timeout: float) -> httpx.AsyncClient:
        client_key = (compressor_url, timeout)
        if self._client is None or getattr(self, "_client_key", None) != client_key:
            self._client = httpx.AsyncClient(base_url=compressor_url, timeout=timeout)
            self._client_key = client_key
        return self._client

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        """Compress messages before LLM call when D-08 dual conditions are met."""
        if os.environ.get("AEP_MODE", "").lower().strip() == "monitor":
            return data

        # LiteLLM's proxy passes the route type ("acompletion") for chat
        # completions; the sync SDK path passes "completion". Accept both.
        if call_type not in ("completion", "acompletion"):
            return data

        # Tag injection (cost attribution) and the iteration guardrail (safety)
        # run for ALL completion calls — independent of whether compression is on.
        # Mutate in place so callers observing `data` see the injected tags
        # (and so identity-based assertions hold).
        litellm_params = data.get("litellm_params", {}) or {}
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        # Accept BOTH tag wire forms (SDK sends a list of "k:v"; older callers a
        # dict) and remember which one arrived so we write back the SAME form —
        # LiteLLM only promotes LIST-form tags to Langfuse trace tags and
        # SpendLogs request_tags, so replacing a list with a dict destroys
        # cost attribution end-to-end.
        _raw_tags = metadata.get("tags")
        _tags_were_list = isinstance(_raw_tags, list)
        tags = _parse_tags(_raw_tags)

        try:
            key_meta = getattr(user_api_key_dict, "metadata", None) or {}
            tags.setdefault("ae.env", key_meta.get("ae.env") or os.environ.get("AEP_ENV", "unknown"))
            tags.setdefault(
                "ae.service",
                key_meta.get("ae.service")
                or getattr(user_api_key_dict, "key_alias", None)
                or os.environ.get("AEP_SERVICE", "unknown"),
            )
            # ae.project: prefer key_meta, else slugify the key alias (same
            # _SLUG_RE pattern as discovery_stamp_hook's fallback identity) so
            # a distinguishable no-SDK caller (e.g. trip-concierge) gets its
            # own project bucket instead of always collapsing into "default"
            # (which is excluded from economics ingestion). Only a truly
            # anonymous/shared key falls through to "default".
            _cb_alias = getattr(user_api_key_dict, "key_alias", None)
            _cb_project = (
                key_meta.get("ae.project")
                or (_SLUG_RE.sub("-", str(_cb_alias).lower()).strip("-") if _cb_alias else None)
                or "default"
            )
            tags.setdefault("ae.project", _cb_project)
            # OPA is disabled (manager decision, 2026-07-30) — required-tags
            # enforcement was the only reason these three used to fall back to
            # the literal string "unknown" (so OPA's tags_compliant rule
            # wouldn't 403 the call). Now that OPA is out of the callback
            # chain, only stamp a real value when one exists — same "no
            # 'unknown' noise" rule already used below for capture signals —
            # so genuinely-untagged calls show up as genuinely untagged in
            # Attribution/Tag Compliance instead of faking full coverage.
            if key_meta.get("ae.team"):
                tags.setdefault("ae.team", key_meta["ae.team"])
            if key_meta.get("ae.feature"):
                tags.setdefault("ae.feature", key_meta["ae.feature"])
            if key_meta.get("ae.agent_name"):
                tags.setdefault("ae.agent_name", key_meta["ae.agent_name"])
            tags.setdefault("ae.model", data.get("model"))
            # --- No-SDK discovery capture signals (ADR-0014) -----------------
            # Stamp whatever the gateway can observe about the caller so the
            # AIE agent-discovery job can infer ae.environment / ae.project
            # from Langfuse traces alone. LiteLLM attaches the raw incoming
            # request at data["proxy_server_request"]; fall back to
            # metadata["headers"] (older LiteLLM versions). Only stamp values
            # that exist — no "unknown" noise. Setdefault: SDK/caller wins.
            try:
                _psr = data.get("proxy_server_request") or {}
                _headers = _psr.get("headers") if isinstance(_psr, dict) else None
                if not isinstance(_headers, dict):
                    _headers = metadata.get("headers") if isinstance(metadata.get("headers"), dict) else {}
                _h = {str(k).lower(): v for k, v in _headers.items()}
                _fwd = _h.get("x-forwarded-for") or _h.get("x-real-ip")
                _client_ip = str(_fwd).split(",")[0].strip() if _fwd else None
                _host = _h.get("host") or (
                    _psr.get("url", "").split("://", 1)[-1].split("/", 1)[0]
                    if isinstance(_psr, dict) and _psr.get("url") else None
                )
                _ua = _h.get("user-agent")
                _alias = getattr(user_api_key_dict, "key_alias", None)
                if _client_ip:
                    tags.setdefault("ae.client_ip", _client_ip)
                if _host:
                    tags.setdefault("ae.client_host", str(_host))
                if _ua:
                    tags.setdefault("ae.user_agent", str(_ua)[:120])
                if _alias:
                    tags.setdefault("ae.key_alias", str(_alias))
            except Exception as _cap_exc:  # never block the call on capture
                logger.debug("aep_hook: capture-signal error (%s) -- continuing", _cap_exc)
            # Promote quality-router breadcrumbs (hook 5 metadata) into tags —
            # LiteLLM's langfuse callback reliably persists TAGS on the trace,
            # while request metadata does NOT surface on the trace root.
            # Economics /metrics/tier-auto-distribution reads these tags.
            for _meta_key, _tag_key in (
                ("ae_route_origin", "ae.route_origin"),
                ("ae_routed_model", "ae.routed_model"),
                ("ae_router_score", "ae.router_score"),
            ):
                _val = metadata.get(_meta_key)
                if _val is not None:
                    tags.setdefault(_tag_key, str(_val))
            if _tags_were_list:
                # Preserve any unparseable original entries, then one "k:v" per tag.
                _passthrough = [
                    t for t in _raw_tags if not (isinstance(t, str) and ":" in t)
                ]
                metadata["tags"] = _passthrough + [f"{k}:{v}" for k, v in tags.items()]
            else:
                metadata["tags"] = tags
            data["metadata"] = metadata
        except Exception as exc:
            logger.warning("aep_hook: tag-inject error (%s) -- continuing", exc)

        max_iterations = litellm_params.get("aep_max_iterations")
        if max_iterations is not None:
            def _guardrail_block(msg: str) -> _PermissionDeniedError:
                try:
                    request = httpx.Request("POST", "http://aep-guardrail/")
                    response = httpx.Response(403, content=msg.encode(), request=request)
                    return _PermissionDeniedError(
                        message=msg, model=data.get("model", ""),
                        llm_provider="aep-guardrail", response=response,
                    )
                except TypeError:
                    return _PermissionDeniedError(
                        message=msg, model=data.get("model", ""), llm_provider="aep-guardrail",
                    )

            # B9: use the real task id the SDK injects into metadata (ae_task_id /
            # trace_id). The old tags.get('ae.task_id') was never set, so every task
            # collapsed into one shared 'unknown' counter.
            task_id = metadata.get("ae_task_id") or metadata.get("trace_id") or tags.get("ae.task_id")
            if not task_id:
                logger.warning(
                    "aep_hook: aep_max_iterations set but no ae_task_id/trace_id in metadata "
                    "— cannot enforce a per-task cap, skipping guardrail"
                )
            else:
                key = f"aep:iter:{task_id}"
                try:
                    if cache is None:
                        raise RuntimeError("DualCache unavailable")
                    # B9: atomic increment removes the get-then-set race where
                    # concurrent calls all read the same value and overshoot the cap.
                    try:
                        new_count = await cache.async_increment_cache(key, 1)
                    except (AttributeError, NotImplementedError):
                        current = await cache.async_get_cache(key) or 0
                        new_count = int(current) + 1
                        await cache.async_set_cache(key, new_count)
                    if int(new_count) > int(max_iterations):
                        raise _guardrail_block(
                            f"AEP guardrail: task {task_id} exceeded max_iterations={max_iterations}"
                        )
                except _PermissionDeniedError:
                    raise
                except Exception as exc:
                    if _GUARDRAIL_FAIL_CLOSED:
                        logger.error("aep_hook: guardrail counter error (%s) — failing CLOSED, call blocked", exc)
                        raise _guardrail_block(
                            f"AEP guardrail: iteration cap unenforceable for task {task_id} (fail-closed)"
                        )
                    logger.error("aep_hook: guardrail counter error (%s) — proceeding (fail-open)", exc)

        if litellm_params.get("aep_cache_enabled", False) and not litellm_params.get("aep_cache_eval_cleared", False):
            logger.warning(
                "aep_hook: aep_cache_eval_cleared=False -- cache lever action-item NOT auto-applicable"
            )

        # Check per-feature compression config (set by CP when prompt_compress action item applied).
        # This takes priority over the litellm_params flags which are model-level only.
        # Uses the module reference bound at import time (_cch) — importing
        # "hooks.cache_control_hook" lazily here can fail in the proxy, where
        # the config loader doesn't guarantee /app/gateway is on sys.path.
        _per_feature_compress = False
        _feature_key = ""
        try:
            if _cch is not None:
                metadata = data.get("metadata") or {}
                tags_for_compress = _cch.normalize_tags(metadata)
                _project = tags_for_compress.get("ae.project", "")
                _feature_key = tags_for_compress.get("ae.feature", "")
                _per_feature_compress = bool(
                    _cch._feature_compression_config.get(f"{_project}:{_feature_key}")
                )
        except Exception:
            pass

        if not _per_feature_compress and not litellm_params.get("aep_compress_enabled", False):
            return data

        # Per-feature config is set only after eval passes (CP enforces eval gate before apply).
        # litellm_params.aep_eval_cleared remains the gate for the model-level path.
        if not _per_feature_compress and not litellm_params.get("aep_eval_cleared", False):
            logger.debug("aep_hook: aep_eval_cleared=False -- compression skipped")
            return data

        messages = data.get("messages", [])
        if not messages:
            return data

        # Prefer the ae.feature tag from the request (what CP seeds cache
        # entries under); fall back to litellm_params extraction.
        feature = _feature_key or _extract_feature(litellm_params)

        # System prompt compression (static -- compress once, reuse forever)
        messages, sys_meta = await self._apply_system_compression(messages, feature)

        # User prompt compression (per-call, threshold-gated)
        messages, user_meta = await self._apply_user_compression(messages)

        data["messages"] = messages

        # Record compression stats in metadata (Langfuse enrichment). Do NOT
        # write data["litellm_params"]: in the proxy, `data` is the request
        # payload forwarded to the provider — an injected litellm_params key
        # reaches Azure and 400s ("Unrecognized request argument supplied:
        # litellm_params"). Latent for ages because the call_type guard kept
        # this hook from ever running; surfaced the moment compression went
        # live. Metadata is stripped by LiteLLM before the provider call.
        if sys_meta or user_meta:
            md = data.get("metadata")
            if not isinstance(md, dict):
                md = {}
            md.update(sys_meta)
            md.update(user_meta)
            data["metadata"] = md

        return data


# Module-level instance referenced by proxy_config.yaml dot-notation path:
# callbacks: ["gateway.callbacks.aep_compression_logger"]
AEPGatewayLogger = AEPCompressionLogger
aep_gateway_logger = AEPGatewayLogger()
aep_compression_logger = aep_gateway_logger
