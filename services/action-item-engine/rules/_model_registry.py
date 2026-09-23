"""Runtime model/tier/pricing registry sourced from the gateway's /model/info.

Makes the AIE model-agnostic: instead of hardcoding model names, tiers and
prices (which only matched OUR Azure deployment), the registry derives them
from the LiteLLM gateway's live ``GET /model/info`` — the same config a
self-deploying customer edits to plug in their own providers.

Customer contract (documented in the deploy guide): every chat model in the
gateway's ``model_list`` should carry, under ``model_info`` (either directly
or nested in ``model_info.metadata`` — both shapes are accepted):

    tier_name: high | mid | low       # AEP's fixed 3-tier ladder
    input_cost_per_token: <usd>
    output_cost_per_token: <usd>

LiteLLM also auto-populates ``model_info.input/output_cost_per_token`` from
its built-in cost map for known model names, so pricing usually works even
without explicit annotation; ``tier_name`` is what unlocks the tier-aware
rules (model_downgrade, smart_routing).

Fail-open (ADR-0006): if the gateway is unreachable or exposes no usable
models, the registry falls back to the static tables that mirror our own
deployment (``rules/_pricing.py`` + the legacy tier maps kept below), so
rules keep working exactly as before this module existed.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from rules._pricing import DEFAULT_INPUT_COST_PER_TOKEN, MODEL_PRICING

logger = logging.getLogger(__name__)

try:
    import ssl as _ssl

    import truststore as _truststore

    _SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:
    _SSL_VERIFY = True

# Fixed 3-tier contract, most→least capable/expensive: tier-high (highest/most
# expensive, backed by the "sol" Azure deployment), tier-mid ("terra"),
# tier-low ("luna"). tier_name metadata values ("high"/"mid"/"low") map onto
# these canonical aliases. Legacy gateway configs that still emit tier_name
# "frontier"/"oss" are also accepted for backward compatibility.
TIER_LADDER_FULL = ["tier-high", "tier-mid", "tier-low"]
_TIER_NAME_TO_ALIAS = {
    "high": "tier-high", "frontier": "tier-high",
    "mid": "tier-mid",
    "low": "tier-low", "oss": "tier-low",
}

# ── Static fallback (mirrors OUR Azure deployment; used when the gateway is
# unreachable). These are the pre-registry constants from model_downgrade.py.
_STATIC_TIER_TO_MODEL = {
    "tier-high": "azure/gpt-5.6-sol",
    "tier-mid": "azure/gpt-5.6-terra",
    "tier-low": "azure/gpt-5.6-luna",
}
_STATIC_MODEL_TO_TIER = {
    "azure/gpt-5.6-sol": "tier-high", "gpt-5.6-sol": "tier-high", "tier-high": "tier-high",
    "tier-auto": "tier-high",
    "azure/gpt-5.6-terra": "tier-mid", "gpt-5.6-terra": "tier-mid", "tier-mid": "tier-mid",
    "azure/gpt-5.6-luna": "tier-low", "gpt-5.6-luna": "tier-low", "tier-low": "tier-low",
}

_DEFAULT_TTL_SECONDS = 600
_FAILURE_TTL_SECONDS = 60  # retry sooner after a failed fetch
_FETCH_TIMEOUT = 10.0

# Non-chat modes never participate in tier routing/pricing decisions.
_NON_CHAT_MODES = {"embedding", "image_generation", "audio_transcription", "audio_speech", "rerank", "moderation"}


@dataclass
class ModelRegistry:
    """Resolved model/tier/pricing view. All lookups are total (never raise)."""

    pricing: dict[str, tuple[float, float]] = field(default_factory=dict)
    model_to_tier: dict[str, str] = field(default_factory=dict)
    tier_to_model: dict[str, str] = field(default_factory=dict)
    tier_ladder: list[str] = field(default_factory=list)  # subset of TIER_LADDER_FULL, high→low
    frontier_models: frozenset[str] = frozenset()
    source: str = "static"  # "gateway" | "static"

    # ── lookups ──
    def tier_of(self, model: Optional[str]) -> Optional[str]:
        """Resolve a concrete/aliased model name to its gateway tier."""
        if not model:
            return None
        return self.model_to_tier.get(model) or self.model_to_tier.get(model.split("/")[-1])

    def candidate_tiers_below(self, model: Optional[str]) -> list[str]:
        """Tiers strictly cheaper than ``model``'s tier, cheapest first.

        Empty when the model is already at the cheapest tier or unrecognized —
        callers must treat empty as "rule does not apply" (honest no-op).
        """
        tier = self.tier_of(model)
        if tier is None or tier not in self.tier_ladder:
            return []
        below = self.tier_ladder[self.tier_ladder.index(tier) + 1:]  # ladder is high→low
        return list(reversed(below))  # cheapest first

    def model_for_tier(self, tier: str) -> str:
        """Representative concrete model for a tier alias (falls back to the alias)."""
        return self.tier_to_model.get(tier, tier)

    def is_frontier(self, model: Optional[str]) -> bool:
        if not model:
            return False
        return model in self.frontier_models or self.tier_of(model) == self.frontier_tier()

    def frontier_tier(self) -> Optional[str]:
        return self.tier_ladder[0] if self.tier_ladder else None

    def frontier_model(self) -> Optional[str]:
        """Representative model of the most expensive tier (None when tierless)."""
        tier = self.frontier_tier()
        return self.tier_to_model.get(tier) if tier else None

    def judge_model(self) -> str:
        """Default LLM-as-judge model: mid tier when present, else cheapest tier."""
        if "tier-mid" in self.tier_ladder:
            return "tier-mid"
        if self.tier_ladder:
            return self.tier_ladder[-1]
        return "tier-mid"  # static-fallback ladder always has it; ultimate default

    def pricing_for(self, model: Optional[str], default: tuple[float, float]) -> tuple[float, float]:
        """(input, output) per-token USD for ``model``; ``default`` when unknown."""
        if not model:
            return default
        entry = self.pricing.get(model) or self.pricing.get(model.split("/")[-1])
        return entry if entry else default

    def input_cost(self, model: Optional[str], default: float = DEFAULT_INPUT_COST_PER_TOKEN) -> float:
        if not model:
            return default
        entry = self.pricing.get(model) or self.pricing.get(model.split("/")[-1])
        return entry[0] if entry else default


def _static_registry() -> ModelRegistry:
    return ModelRegistry(
        pricing=dict(MODEL_PRICING),
        model_to_tier=dict(_STATIC_MODEL_TO_TIER),
        tier_to_model=dict(_STATIC_TIER_TO_MODEL),
        tier_ladder=list(TIER_LADDER_FULL),
        frontier_models=frozenset(
            m for m, t in _STATIC_MODEL_TO_TIER.items() if t == "tier-high"
        ),
        source="static",
    )


def _meta(model_info: dict, key: str) -> Any:
    """Read ``key`` from model_info, accepting both flat and metadata-nested shapes."""
    val = model_info.get(key)
    if val is not None:
        return val
    metadata = model_info.get("metadata")
    if isinstance(metadata, dict):
        return metadata.get(key)
    return None


def build_registry(model_info_entries: list[dict]) -> ModelRegistry:
    """Pure builder: /model/info ``data`` list → ModelRegistry (gateway-sourced).

    Two passes: (1) collect pricing + explicit tier_name per alias AND per
    underlying model; (2) aliases without an explicit tier inherit the tier of
    another alias that shares the same underlying model (covers direct aliases
    like ``gpt-5.6-terra`` deployed alongside ``tier-mid``).
    """
    pricing: dict[str, tuple[float, float]] = {}
    model_to_tier: dict[str, str] = {}
    tier_members: dict[str, list[str]] = {}
    underlying_tier: dict[str, str] = {}
    alias_underlying: dict[str, str] = {}

    for entry in model_info_entries:
        if not isinstance(entry, dict):
            continue
        alias = entry.get("model_name")
        if not alias or not isinstance(alias, str):
            continue
        mi = entry.get("model_info") or {}
        if not isinstance(mi, dict):
            mi = {}
        if mi.get("mode") in _NON_CHAT_MODES:
            continue
        lp = entry.get("litellm_params") or {}
        underlying = lp.get("model") if isinstance(lp, dict) else None
        underlying_base = underlying.split("/")[-1] if isinstance(underlying, str) else None

        # Pricing: flat model_info fields (LiteLLM standard, auto-filled from its
        # cost map) take priority; metadata-nested accepted for custom deployments.
        try:
            in_cost = _meta(mi, "input_cost_per_token")
            out_cost = _meta(mi, "output_cost_per_token")
            if in_cost is not None and out_cost is not None:
                price = (float(in_cost), float(out_cost))
                for name in (alias, underlying, underlying_base):
                    if name and name not in pricing:
                        pricing[name] = price
        except (TypeError, ValueError):
            pass

        if underlying:
            alias_underlying[alias] = underlying

        tier_name = _meta(mi, "tier_name")
        tier_alias = _TIER_NAME_TO_ALIAS.get(str(tier_name).lower()) if tier_name else None
        if tier_alias:
            for name in (alias, underlying, underlying_base):
                if name and name not in model_to_tier:
                    model_to_tier[name] = tier_alias
            if underlying:
                underlying_tier.setdefault(underlying, tier_alias)
            # tier-auto is a router alias, never a tier representative
            if alias != "tier-auto" and underlying_base:
                tier_members.setdefault(tier_alias, []).append(underlying_base)

    # Pass 2: tierless aliases inherit via shared underlying model.
    for alias, underlying in alias_underlying.items():
        if alias not in model_to_tier and underlying in underlying_tier:
            model_to_tier[alias] = underlying_tier[underlying]

    ladder = [t for t in TIER_LADDER_FULL if t in tier_members or t in model_to_tier.values()]

    tier_to_model: dict[str, str] = {}
    for tier in ladder:
        members = tier_members.get(tier, [])
        # Prefer the underlying model of the alias literally named e.g. "tier-mid".
        canonical = alias_underlying.get(tier)
        canonical_base = canonical.split("/")[-1] if canonical else None
        tier_to_model[tier] = canonical_base or (members[0] if members else tier)
    # Legacy alias back-compat: some old callers still ask for "tier-frontier".
    if "tier-high" in tier_to_model:
        tier_to_model.setdefault("tier-frontier", tier_to_model["tier-high"])
        model_to_tier.setdefault("tier-frontier", "tier-high")

    frontier: frozenset[str] = frozenset()
    if ladder:
        frontier = frozenset(m for m, t in model_to_tier.items() if t == ladder[0])

    return ModelRegistry(
        pricing=pricing,
        model_to_tier=model_to_tier,
        tier_to_model=tier_to_model,
        tier_ladder=ladder,
        frontier_models=frontier,
        source="gateway",
    )


# ── TTL-cached fetch ──
_cached: ModelRegistry | None = None
_cached_at: float = 0.0
_cached_ok: bool = False


def _ttl() -> float:
    try:
        return float(os.environ.get("AEP_MODEL_REGISTRY_TTL_SECONDS", str(_DEFAULT_TTL_SECONDS)))
    except ValueError:
        return float(_DEFAULT_TTL_SECONDS)


def invalidate_cache() -> None:
    """Test hook / manual refresh."""
    global _cached, _cached_at, _cached_ok
    _cached = None
    _cached_at = 0.0
    _cached_ok = False


async def get_registry() -> ModelRegistry:
    """Gateway-sourced registry with TTL cache; static fallback on any failure.

    Never raises. Failed fetches are cached briefly (_FAILURE_TTL_SECONDS) so a
    down gateway doesn't add a timeout to every rule evaluation.
    """
    global _cached, _cached_at, _cached_ok
    now = time.monotonic()
    if _cached is not None:
        age = now - _cached_at
        if age < (_ttl() if _cached_ok else _FAILURE_TTL_SECONDS):
            return _cached

    if os.environ.get("AEP_MODEL_REGISTRY_ENABLED", "true").strip().lower() in ("0", "false", "no"):
        _cached, _cached_at, _cached_ok = _static_registry(), now, True
        return _cached

    base_url = os.environ.get(
        "LITELLM_ADMIN_URL",
        os.environ.get("LITELLM_URL", "http://localhost:4000"),
    ).rstrip("/").removesuffix("/v1")
    key = os.environ.get("LITELLM_MASTER_KEY", "")
    try:
        async with httpx.AsyncClient(
            base_url=base_url,
            timeout=_FETCH_TIMEOUT,
            verify=_SSL_VERIFY,
            headers={"Authorization": f"Bearer {key}"} if key else {},
        ) as client:
            resp = await client.get("/model/info")
            resp.raise_for_status()
            data = resp.json().get("data") or []
        registry = build_registry(data)
        if not registry.pricing and not registry.tier_ladder:
            raise ValueError("gateway /model/info returned no usable models")
        if not registry.tier_ladder:
            logger.warning(
                "model_registry: gateway models carry no tier_name metadata — "
                "tier-aware rules (model_downgrade, smart_routing) will no-op. "
                "Add model_info.metadata.tier_name (high|mid|low) to proxy_config."
            )
        _cached, _cached_at, _cached_ok = registry, now, True
        logger.info(
            "model_registry: loaded from gateway (%d priced models, ladder=%s)",
            len(registry.pricing), registry.tier_ladder,
        )
        return registry
    except Exception as exc:
        logger.warning("model_registry: gateway fetch failed (%r) — using static fallback", exc)
        _cached, _cached_at, _cached_ok = _static_registry(), now, False
        return _cached
