"""Canonical AEP model rate card — the single source of truth for model pricing.

This module is the **authoring** site. Nothing imports it at runtime: every service's
Docker build context is its own directory (see ADR-0010 section 6), so cross-package
imports are not available in containers. Instead, `codegen.py` renders a committed
artifact into each consumer's own tree:

    ae_contracts/pricing.py  (here, authoritative)
      |- generates -> services/action-item-engine/rules/_pricing_generated.py
      +- generates -> apps/dashboard/lib/generated/modelPricing.generated.ts

Regenerate with `python scripts/sync_contracts.py`; CI runs `--check` so drift is a
build failure. This replaces the old `scripts/check_pricing_parity.py`, which compared
two hand-maintained copies after the fact.

Prices are authored as **decimal strings in USD per 1,000,000 tokens** — the unit the
vendor price lists use. Strings (not floats) keep the conversion to per-token exact via
`Decimal`, so the generated Python literals are byte-stable across runs and match the
values that were previously hand-written.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

_PER_MILLION = Decimal("1000000")


@dataclass(frozen=True)
class ModelPrice:
    """One row of the rate card.

    ``input_per_1m`` / ``output_per_1m`` are decimal strings in USD per 1M tokens.
    ``label`` is the human-facing name the dashboard renders.
    """

    label: str
    input_per_1m: str
    output_per_1m: Optional[str] = None

    @property
    def input_per_token(self) -> Decimal:
        return Decimal(self.input_per_1m) / _PER_MILLION

    @property
    def output_per_token(self) -> Optional[Decimal]:
        if self.output_per_1m is None:
            return None
        return Decimal(self.output_per_1m) / _PER_MILLION


# ─────────────────────────────────────────────────────────────────────────────────
# The rate card.
#
# Keys are every model identifier that can appear in a Langfuse trace or a LiteLLM
# spend log: router aliases, bare deployment names, and provider-prefixed names.
# Adding a model here is the ONLY edit needed — both consumers regenerate from it.
# ─────────────────────────────────────────────────────────────────────────────────
RATE_CARD: dict[str, ModelPrice] = {
    # ── Azure AI Foundry — the 3-tier ladder (tier-high=sol, tier-mid=terra, tier-low=luna) ──
    # Deployment name is the full model id gpt-5.6-<tier>; "tier-high"/"tier-mid"/
    # "tier-low" are the LiteLLM router aliases clients actually call.
    "tier-high":            ModelPrice("GPT-5.6 Sol",           "5.00",  "15.00"),
    "azure/gpt-5.6-sol":    ModelPrice("GPT-5.6 Sol (Azure)",   "5.00",  "15.00"),
    "gpt-5.6-sol":          ModelPrice("GPT-5.6 Sol (Azure)",   "5.00",  "15.00"),
    "tier-mid":             ModelPrice("GPT-5.6 Terra",         "2.50",  "10.00"),
    "azure/gpt-5.6-terra":  ModelPrice("GPT-5.6 Terra (Azure)", "2.50",  "10.00"),
    "gpt-5.6-terra":        ModelPrice("GPT-5.6 Terra (Azure)", "2.50",  "10.00"),
    "tier-low":             ModelPrice("GPT-5.6 Luna",          "0.15",  "0.60"),
    "azure/gpt-5.6-luna":   ModelPrice("GPT-5.6 Luna (Azure)",  "0.15",  "0.60"),
    "gpt-5.6-luna":         ModelPrice("GPT-5.6 Luna (Azure)",  "0.15",  "0.60"),
    # ── Legacy aliases (pre-rename model names) — same deployments/prices as the
    # sol/terra/luna tier ladder above, kept so action items created before the
    # gpt-5.2-chat/gpt-4o/gpt-4o-mini -> sol/terra/luna rename still resolve cost.
    "gpt-5.2-chat":         ModelPrice("GPT-5.2 Chat",          "5.00",  "15.00"),
    "azure/gpt-5.2-chat":   ModelPrice("GPT-5.2 Chat (Azure)",  "5.00",  "15.00"),
    "gpt-4o":               ModelPrice("GPT-4o",                "2.50",  "10.00"),
    "azure/gpt-4o":         ModelPrice("GPT-4o (Azure)",        "2.50",  "10.00"),
    "gpt-4o-mini":          ModelPrice("GPT-4o Mini",           "0.15",  "0.60"),
    "azure/gpt-4o-mini":    ModelPrice("GPT-4o Mini (Azure)",   "0.15",  "0.60"),
    # Bare "sol"/"terra"/"luna" — the brief transitional alias names between the
    # sol/terra/luna rename and its same-day partial revert back to tier-high/mid/low.
    "sol":                  ModelPrice("GPT-5.6 Sol (Azure)",   "5.00",  "15.00"),
    "terra":                ModelPrice("GPT-5.6 Terra (Azure)", "2.50",  "10.00"),
    "luna":                 ModelPrice("GPT-5.6 Luna (Azure)",  "0.15",  "0.60"),
    # ── Anthropic ──
    "claude-sonnet-4-6":    ModelPrice("Claude Sonnet 4.6",     "3.00",  "15.00"),
    "claude-haiku-4-5":     ModelPrice("Claude Haiku 4.5",      "0.80",  "4.00"),
    "claude-opus-4-8":      ModelPrice("Claude Opus 4.8",       "15.00", "75.00"),
}

# The model whose input rate is the conservative floor for unknown models. Using the
# cheapest tier keeps compression/downgrade savings from being overstated. Derived
# rather than hardcoded so it cannot drift from the rate card.
DEFAULT_PRICING_MODEL = "tier-low"

# Batch API headline discount vs synchronous calls (OpenAI/Anthropic standard).
BATCH_API_DISCOUNT = "0.5"


def default_input_cost_per_token() -> Decimal:
    """Conservative per-token input floor for unrecognized models."""
    return RATE_CARD[DEFAULT_PRICING_MODEL].input_per_token


def format_per_token(value: Decimal) -> str:
    """Render a per-token Decimal as a plain fixed-point literal.

    ``Decimal("0.15") / 1e6`` is ``1.5E-7``; emitting that verbatim would produce
    ``1.5E-7`` in generated source. Fixed-point with trailing zeros stripped gives
    ``0.00000015`` — numerically identical and matching the previous hand-written form.
    """
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"
