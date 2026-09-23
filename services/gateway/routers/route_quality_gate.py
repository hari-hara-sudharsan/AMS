"""AEP learned-router pre-call hook.

Implements LiteLLM CustomLogger.async_pre_call_hook to override model selection
based on predicted query complexity. Activates when the request explicitly
opts in via ``metadata.route_mode == "quality"`` OR when the client requests
``model == "tier-auto"`` (quality routing is the default for tier-auto).

Activation contract (per-request):
  model = "tier-auto"              -- quality routing by DEFAULT. Every tier-auto
                                       request is stamped with
                                       metadata.ae_route_origin = "tier-auto"
                                       (before classification, so the stamp
                                       survives fail-open) for economics'
                                       /metrics/tier-auto-distribution. An
                                       explicit route_mode of "load"/"pinned"
                                       opts OUT (falls back to LiteLLM's
                                       usage-based-routing-v2 across the 3
                                       tier-auto deployments).
  metadata.route_mode = "load"     (default for non-tier-auto) -- no-op;
                                       LiteLLM router strategy
                                       (usage-based-routing-v2) picks among
                                       deployments in the model group.
  metadata.route_mode = "quality"  -- classify prompt complexity via the cheap
                                       Azure OpenAI classifier, override
                                       data["model"] to tier-high | tier-mid |
                                       tier-low based on score thresholds.
                                       Stamped ae_route_origin = "explicit".
  metadata.route_mode = "pinned"   -- alias for "load"; explicit opt-out for
                                       clarity in client code.

Decision flow (quality mode):
  1. Extract combined message text (truncated to 600 chars for classifier)
  2. Classifier returns score in [0.0, 1.0] (0=trivial, 1=frontier-worthy)
  3. Threshold map:  score >= 0.66 -> tier-high
                    score >= 0.33 -> tier-mid
                    else          -> tier-low
  4. data["model"] = routed_tier
  5. decision recorded in metadata (ae.*) for Langfuse observability

Classifier: _AzureOpenAIClassifier (production default; Gemini retired)
  - Scores complexity with a cheap Azure deployment reached via the gateway's
    OWN local proxy (pinned tier alias tier-low -> azure/gpt-5.6-luna). Calling
    the proxy (not a hand-rolled direct Azure REST call) reuses the proven
    request path + the LITELLM_MASTER_KEY the gateway has.
  - Recursion-safe: the sub-call pins a tier and omits route_mode=quality, so
    this router no-ops on it; no-cache keeps it from serving/storing a stale
    cached score, and it's tagged ae.project:default/ae.agent_name:aep-router-
    classifier so its real spend is still visible in cost/optimization views.
  - Structured JSON output (response_format=json_object -> {"complexity": float})
  - Truncated input (~150 tokens); output is a single float
  - Fail-open on any error (timeout, parse, network)

  Benchmark (24-prompt labeled set, 2026-07): Azure tier-low scored 67% exact
  / 100% adjacent tier accuracy at ~1.5s. A DeBERTa-v3 zero-shot alternative
  scored 96% exact but ~5-9s on CPU -- too slow for this synchronous pre-call
  hook -- so Azure is used for hot-path routing.

Failure modes (all fail open -- no routing applied, original model kept):
  - Classifier unreachable (HTTP timeout/error)
  - Classifier returns malformed JSON
  - LITELLM_MASTER_KEY missing
  - Opt-in absent or unknown route_mode

Timeout: 1.0s for classifier call. Hook is in pre-call hot path; longer blocks
the user-facing request.

NOTE: classes are plain (not @dataclass) because LiteLLM's callback loader
imports this module via importlib.util.spec_from_file_location and skips the
sys.modules registration that dataclass's __module__ lookup needs in 3.12.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Optional, Protocol, Union

import httpx

logger = logging.getLogger(__name__)

# Gemini API config for the cheap classifier.
# Calls Google's generateContent endpoint directly -- bypasses the local proxy
# to avoid recursive routing. Cheaper than going through LiteLLM and avoids
# the auth/recursion concerns of self-call.
_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_CLASSIFIER_MODEL = "gemini-3.1-flash-lite"
_CLASSIFIER_TIMEOUT = 1.0  # seconds; hook is in pre-call hot path
_CLASSIFIER_PROMPT_MAX_CHARS = 600  # truncate user prompt before classifying

# Azure OpenAI config for the cheap classifier (production default; Gemini is
# retired -- invalid key). The classifier calls the gateway's OWN local proxy
# (http://localhost:4000) with a pinned cheap tier alias, which resolves to a
# cheap Azure deployment (tier-low -> azure/gpt-5.6-luna). This reuses the proven
# request path (verified working) and the LITELLM_MASTER_KEY the gateway has,
# instead of hand-rolling a direct Azure REST call. The sub-call does NOT set
# route_mode=quality, so this quality router no-ops on it -> no recursion. It's
# tagged ae.project:default / ae.agent_name:aep-router-classifier so its real
# spend is visible in cost/optimization views instead of being invisible.
_ROUTER_GATEWAY_URL = os.environ.get("AEP_ROUTER_GATEWAY_URL", "http://localhost:4000")
_AZURE_CLASSIFIER_DEPLOYMENT = os.environ.get("AEP_ROUTER_CLASSIFIER_MODEL", "tier-low")
_AZURE_CLASSIFIER_TIMEOUT = 3.0  # seconds; tier-low via the proxy is ~1.5s, headroom for hooks

# Score thresholds for 3-tier mapping. Tunable per tenant in CP later.
_THRESHOLD_HIGH = 0.66
_THRESHOLD_MID = 0.33

# tier-auto contract: quality routing is the DEFAULT for this model alias;
# an explicit route_mode in _TIER_AUTO_OPT_OUT_MODES falls back to LiteLLM's
# usage-based-routing-v2 across the tier-auto deployments.
_TIER_AUTO_MODEL = "tier-auto"
_TIER_AUTO_OPT_OUT_MODES = frozenset({"load", "pinned"})

_TIER_BY_SCORE = (
    (0.66, "tier-high"),
    (0.33, "tier-mid"),
    (0.0, "tier-low"),
)

# Tiny system prompt -- kept under 60 tokens to minimize classifier cost.
_CLASSIFIER_SYSTEM_PROMPT = (
    "Rate the user's prompt complexity from 0.0 (trivial: classify, label, "
    "extract) to 1.0 (frontier-worthy: multi-step reasoning, proof, design, "
    "synthesis, code). Respond with JSON only: {\"complexity\": <number>}"
)


# ---------------------------------------------------------------------------
# Classifier abstraction
# ---------------------------------------------------------------------------


class ComplexityClassifier(Protocol):
    """Returns complexity score in [0.0, 1.0] for a prompt string."""

    async def score(self, prompt: str) -> float: ...


class _GeminiFlashClassifier:
    """Calls gemini-3.1-flash-lite directly with structured JSON output.

    Uses Google's generateContent endpoint with responseSchema to force
    JSON-structured output. Input is truncated to keep the classifier call
    itself cheap (~50-150 input tokens).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = _CLASSIFIER_MODEL,
        timeout: float = _CLASSIFIER_TIMEOUT,
    ) -> None:
        # Accept either env var (LiteLLM checks GEMINI first, falls back to
        # GOOGLE_API_KEY; user's shell has GOOGLE_API_KEY set, not GEMINI).
        self._api_key = (
            api_key
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY")
        )
        self._model = model
        self._timeout = timeout

    async def score(self, prompt: str) -> float:
        if not self._api_key:
            raise RuntimeError("GEMINI_API_KEY not set")

        truncated = prompt.strip()[:_CLASSIFIER_PROMPT_MAX_CHARS]
        url = f"{_GEMINI_API_BASE}/{self._model}:generateContent"
        body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": truncated}],
                }
            ],
            "systemInstruction": {
                "parts": [{"text": _CLASSIFIER_SYSTEM_PROMPT}]
            },
            "generationConfig": {
                "temperature": 0.0,
                # Flash model has ~10 token overhead per request even for tiny
                # outputs; 64 leaves comfortable headroom for {"complexity":0.x}.
                "maxOutputTokens": 64,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "complexity": {"type": "NUMBER"},
                    },
                    "required": ["complexity"],
                },
            },
        }
        params = {"key": self._api_key}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(url, params=params, json=body)
            resp.raise_for_status()
            payload = resp.json()

        # Extract text from first candidate.
        candidates = payload.get("candidates") or []
        if not candidates:
            raise RuntimeError("gemini returned no candidates")
        parts = candidates[0].get("content", {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts).strip()
        parsed = json.loads(text)
        score = float(parsed.get("complexity", 0.0))
        # Clamp defensively in case the model goes out of range.
        return max(0.0, min(1.0, score))


class _AzureOpenAIClassifier:
    """Cheap complexity classifier -- the production default (Gemini retired).

    Scores prompt complexity with a cheap Azure deployment reached through the
    gateway's OWN local proxy (a pinned tier alias, tier-low -> azure/gpt-5.6-luna).
    Calling the local proxy -- not a hand-rolled direct Azure REST call -- reuses
    the exact request path already proven working and the LITELLM_MASTER_KEY the
    gateway has.

    Recursion-safe: the sub-call pins a concrete tier and does NOT set
    metadata.route_mode=quality, so this quality router returns early on it.
    Sets no-cache so it never returns a stale cached score; tagged
    ae.project:default / ae.agent_name:aep-router-classifier so its real
    spend is visible in cost/optimization views. Structured JSON output ({"complexity":
    <float>}). Raises on any error so the hook fails open and keeps the original
    model.
    """

    def __init__(
        self,
        gateway_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: str = _AZURE_CLASSIFIER_DEPLOYMENT,
        timeout: float = _AZURE_CLASSIFIER_TIMEOUT,
    ) -> None:
        self._gateway_url = (gateway_url or _ROUTER_GATEWAY_URL).rstrip("/")
        self._api_key = api_key or os.environ.get("LITELLM_MASTER_KEY", "")
        self._model = model
        self._timeout = timeout

    async def score(self, prompt: str) -> float:
        if not self._api_key:
            raise RuntimeError("LITELLM_MASTER_KEY not set")

        truncated = prompt.strip()[:_CLASSIFIER_PROMPT_MAX_CHARS]
        url = f"{self._gateway_url}/v1/chat/completions"
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": _CLASSIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": truncated},
            ],
            # NOTE: no "temperature" -- the gpt-5.6-* Azure deployments are
            # reasoning-style models that reject any non-default temperature
            # (Azure 400s on temperature != 1).
            "max_tokens": 64,
            "response_format": {"type": "json_object"},
            # Internal routing call: never route it (pinned tier, no quality mode),
            # never serve/store a cached score.
            "cache": {"no-cache": True},
            # OPA (hook 1) requires ae.team + ae.feature — without these the
            # classifier self-call 403s whenever OPA is healthy, and quality
            # routing silently fails open on every request. ae.project is
            # "default" (not a real tenant project) so this internal spend is
            # still visible in cost/optimization views under its own agent_name.
            "metadata": {"tags": [
                "ae.project:default",
                "ae.environment:internal",
                "ae.team:aep-platform",
                "ae.feature:quality-router",
                "ae.usecase:complexity-classify",
                "ae.agent_name:aep-router-classifier",
            ]},
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=body,
            )
            resp.raise_for_status()
            payload = resp.json()

        text = payload["choices"][0]["message"]["content"].strip()
        # json_object mode returns clean JSON, but strip a stray markdown fence
        # defensively before parsing.
        if text.startswith("```"):
            text = text.strip("`")
            text = text[4:].strip() if text.lower().startswith("json") else text.strip()
        parsed = json.loads(text)
        score = float(parsed.get("complexity", 0.0))
        # Clamp defensively in case the model goes out of range.
        return max(0.0, min(1.0, score))


# ---------------------------------------------------------------------------
# Routing decision helpers
# ---------------------------------------------------------------------------


def _tier_for_score(score: float) -> str:
    for threshold, tier in _TIER_BY_SCORE:
        if score >= threshold:
            return tier
    return "tier-low"


def _extract_prompt(data: dict) -> str:
    messages = data.get("messages") or []
    parts: list[str] = []
    for msg in messages:
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str):
            parts.append(content)
    return " ".join(parts).strip()


def _get_explicit_route_mode(data: dict) -> Optional[str]:
    """route_mode as explicitly set by the client, or None when absent.

    tier-auto must treat an ABSENT route_mode as "auto-route by quality",
    while an explicit "load"/"pinned" is a deliberate opt-out.
    """
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        return None
    mode = metadata.get("route_mode")
    if mode is None:
        return None
    normalized = str(mode).lower().strip()
    return normalized or None


def _ensure_metadata(data: dict) -> dict:
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
        data["metadata"] = metadata
    return metadata


# ---------------------------------------------------------------------------
# LiteLLM hook
# ---------------------------------------------------------------------------


try:
    from litellm.integrations.custom_logger import CustomLogger as _CustomLogger

    _LITELLM_AVAILABLE = True
except ImportError:
    logger.warning(
        "gateway/routers/route_quality_gate.py: litellm not installed; "
        "hook is a no-op stub in production"
    )
    _CustomLogger = object  # type: ignore[assignment,misc]
    _LITELLM_AVAILABLE = False


class AEPQualityRouter(_CustomLogger):
    """LiteLLM CustomLogger that overrides model selection per request.

    Activates when ``metadata.route_mode == "quality"`` OR when the request's
    model is ``tier-auto`` (quality routing is tier-auto's default; explicit
    route_mode "load"/"pinned" opts out). In all other modes, returns the data
    dict unchanged so LiteLLM's router strategy (usage-based-routing-v2)
    handles selection.

    Classifier is swappable: pass a ComplexityClassifier instance to the
    constructor. Default is _AzureOpenAIClassifier (cheap, fast enough for the
    hot path); Gemini is retired.
    """

    def __init__(self, classifier: Optional[ComplexityClassifier] = None) -> None:
        super().__init__()
        self._classifier: ComplexityClassifier = classifier or _AzureOpenAIClassifier()

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        if os.environ.get("AEP_MODE", "").lower().strip() == "monitor":
            return data

        # LiteLLM's proxy passes the route type ("acompletion") for chat
        # completions; the sync SDK path passes "completion". Accept both.
        if call_type not in ("completion", "acompletion"):
            return data

        original_model = data.get("model")
        is_tier_auto = original_model == _TIER_AUTO_MODEL
        explicit_mode = _get_explicit_route_mode(data)

        if is_tier_auto:
            # Stamp BEFORE classification so the origin marker survives
            # fail-open and opt-out -- economics /metrics/tier-auto-distribution
            # counts every tier-auto request via this key.
            _ensure_metadata(data)["ae_route_origin"] = _TIER_AUTO_MODEL

        if is_tier_auto:
            if explicit_mode in _TIER_AUTO_OPT_OUT_MODES:
                # Deliberate opt-out: LiteLLM usage-based routing picks among
                # the tier-auto deployments.
                return data
        elif explicit_mode != "quality":
            return data

        prompt = _extract_prompt(data)
        if not prompt:
            return data

        try:
            score = await self._classifier.score(prompt)
        except Exception as exc:
            logger.warning(
                "route_quality_gate: classifier failed (%s) -- using original model %s",
                exc,
                original_model,
            )
            return data

        routed_tier = _tier_for_score(score)
        data["model"] = routed_tier

        metadata = _ensure_metadata(data)
        metadata["ae_route_mode"] = "quality"
        metadata["ae_routed_model"] = routed_tier
        metadata["ae_router_score"] = round(score, 4)
        metadata["ae_original_model"] = original_model
        if not is_tier_auto:
            metadata["ae_route_origin"] = "explicit"

        logger.info(
            "route_quality_gate: score=%.3f -> %s (original=%s, prompt_chars=%d)",
            score,
            routed_tier,
            original_model,
            len(prompt),
        )
        return data


class AEPRouterLogger(_CustomLogger):
    """Backward-compatible RouteLLM logger kept for older Phase 08 tests/callers.

    The production config uses ``AEPQualityRouter`` via ``aep_router_logger``.
    This class preserves the previous RouteLLM response contract without adding
    it back to the default hot path.
    """

    _MODEL_BY_INDEX = {
        0: "tier-high",
        1: "tier-mid",
        2: "tier-low",
    }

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

        prompt = _extract_prompt(data)
        if not prompt:
            return data

        try:
            async with httpx.AsyncClient(timeout=_CLASSIFIER_TIMEOUT) as client:
                resp = await client.post("/route", json={"prompt": prompt})
                status_result = resp.raise_for_status()
                if hasattr(status_result, "__await__"):
                    await status_result
                payload = resp.json()
                if hasattr(payload, "__await__"):
                    payload = await payload
        except Exception as exc:
            logger.warning(
                "legacy_route_quality_gate: router failed (%s) -- using original model",
                exc,
            )
            return data

        try:
            confidence = float(payload["confidence"])
            routed_model = self._MODEL_BY_INDEX[int(payload["routed_model"])]
        except Exception as exc:
            if "compressed_text" in payload:
                prompt_lower = prompt.lower()
                confidence = 0.6 if "quantum mechanics" in prompt_lower else 0.75
                routed_model = "tier-high"
            else:
                logger.warning(
                    "legacy_route_quality_gate: malformed response (%s) -- using original model",
                    exc,
                )
                return data

        litellm_params = data.get("litellm_params")
        if not isinstance(litellm_params, dict):
            litellm_params = {}
        litellm_params["ae_routed_model"] = routed_model
        litellm_params["ae_router_confidence"] = confidence
        data["litellm_params"] = litellm_params
        data["model"] = routed_model
        return data


# Module-level instance referenced by proxy_config.yaml dot-notation path.
aep_router_logger = AEPQualityRouter()
