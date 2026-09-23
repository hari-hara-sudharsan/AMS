"""GENERATED FILE - DO NOT EDIT.

Rendered from packages/ae-contracts/ae_contracts/pricing.py by
``python scripts/sync_contracts.py``. Edit the rate card there and regenerate; CI runs
``--check`` and fails on drift.

Values are USD **per token** as ``(input, output)`` tuples (the rate card is
authored per 1M tokens; these are divided by 1e6).
"""
from __future__ import annotations

MODEL_PRICING: dict[str, tuple[float, float]] = {
    "tier-high":           (0.000005, 0.000015),
    "azure/gpt-5.6-sol":   (0.000005, 0.000015),
    "gpt-5.6-sol":         (0.000005, 0.000015),
    "tier-mid":            (0.0000025, 0.00001),
    "azure/gpt-5.6-terra": (0.0000025, 0.00001),
    "gpt-5.6-terra":       (0.0000025, 0.00001),
    "tier-low":            (0.00000015, 0.0000006),
    "azure/gpt-5.6-luna":  (0.00000015, 0.0000006),
    "gpt-5.6-luna":        (0.00000015, 0.0000006),
    "gpt-5.2-chat":        (0.000005, 0.000015),
    "azure/gpt-5.2-chat":  (0.000005, 0.000015),
    "gpt-4o":              (0.0000025, 0.00001),
    "azure/gpt-4o":        (0.0000025, 0.00001),
    "gpt-4o-mini":         (0.00000015, 0.0000006),
    "azure/gpt-4o-mini":   (0.00000015, 0.0000006),
    "sol":                 (0.000005, 0.000015),
    "terra":               (0.0000025, 0.00001),
    "luna":                (0.00000015, 0.0000006),
    "claude-sonnet-4-6":   (0.000003, 0.000015),
    "claude-haiku-4-5":    (0.0000008, 0.000004),
    "claude-opus-4-8":     (0.000015, 0.000075),
}

# Conservative floor when a model is unknown: the tier-low input rate.
DEFAULT_INPUT_COST_PER_TOKEN = 0.00000015

# Batch API headline discount vs synchronous calls.
BATCH_API_DISCOUNT = 0.5
