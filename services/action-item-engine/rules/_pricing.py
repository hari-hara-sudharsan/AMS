"""Per-token model pricing for the Action-Item Engine rules.

The rate card itself is **no longer maintained here**. It is authored once in
``packages/ae-contracts/ae_contracts/pricing.py`` and rendered into
``rules/_pricing_generated.py`` by ``python scripts/sync_contracts.py`` (ADR-0010).
CI runs ``sync_contracts.py --check``, so a stale generated table fails the build
instead of silently disagreeing with the dashboard.

This module stays as the stable import surface for the rules — ``MODEL_PRICING``,
``DEFAULT_INPUT_COST_PER_TOKEN``, ``pricing_for`` and ``input_cost_per_token`` keep
their previous signatures and semantics — so no rule or caller changed.

Values are USD **per token**; tuples are ``(input_cost_per_token,
output_cost_per_token)``. To add or reprice a model, edit the rate card and
regenerate; do not edit ``_pricing_generated.py``.
"""
from __future__ import annotations

from typing import Optional

from rules._pricing_generated import (
    DEFAULT_INPUT_COST_PER_TOKEN,
    MODEL_PRICING,
)

__all__ = [
    "MODEL_PRICING",
    "DEFAULT_INPUT_COST_PER_TOKEN",
    "pricing_for",
    "input_cost_per_token",
]


def pricing_for(
    model: Optional[str],
    default: tuple[float, float],
) -> tuple[float, float]:
    """Return ``(input, output)`` per-token cost for ``model``.

    Falls back to ``default`` when the model is unknown or falsy. Callers supply
    a rule-specific default so behavior matches the pre-consolidation code.
    """
    if not model:
        return default
    return MODEL_PRICING.get(model, default)


def input_cost_per_token(
    model: Optional[str],
    default: float = DEFAULT_INPUT_COST_PER_TOKEN,
) -> float:
    """Return the input (prompt) cost per token for ``model``.

    Falls back to ``default`` (tier-low rate) for unknown/falsy models.
    """
    if not model:
        return default
    entry = MODEL_PRICING.get(model)
    return entry[0] if entry else default
