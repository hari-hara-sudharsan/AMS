"""Render the committed per-consumer artifacts from the canonical rate card.

See ADR-0010 section 6 for why this is codegen-and-commit rather than a cross-package
import: each service's Docker build context is its own directory, so
``packages/ae-contracts`` is not reachable at container runtime.

Driven by ``scripts/sync_contracts.py`` (write or ``--check``).
"""
from __future__ import annotations

from .pricing import (
    BATCH_API_DISCOUNT,
    DEFAULT_PRICING_MODEL,
    RATE_CARD,
    default_input_cost_per_token,
    format_per_token,
)

# Relative to the repo root. Keys are stable identifiers used in CLI output.
ARTIFACTS = {
    "aie-pricing": "services/action-item-engine/rules/_pricing_generated.py",
    "dashboard-pricing": "apps/dashboard/lib/generated/modelPricing.generated.ts",
}

_BANNER_SOURCE = "packages/ae-contracts/ae_contracts/pricing.py"
_BANNER_CMD = "python scripts/sync_contracts.py"


def _aligned(formatted_keys: list[str]) -> int:
    """Column width for aligning generated dict entries.

    Takes the already-formatted keys (quotes and colon included) so the longest
    key still gets at least one space before its value.
    """
    return max(len(k) for k in formatted_keys) + 1


def render_python() -> str:
    """Per-token pricing table for the Action-Item Engine rules."""
    width = _aligned([f'"{k}":' for k in RATE_CARD])
    lines = [
        '"""GENERATED FILE - DO NOT EDIT.',
        "",
        f"Rendered from {_BANNER_SOURCE} by",
        f"``{_BANNER_CMD}``. Edit the rate card there and regenerate; CI runs",
        "``--check`` and fails on drift.",
        "",
        "Values are USD **per token** as ``(input, output)`` tuples (the rate card is",
        'authored per 1M tokens; these are divided by 1e6).',
        '"""',
        "from __future__ import annotations",
        "",
        "MODEL_PRICING: dict[str, tuple[float, float]] = {",
    ]
    for model, price in RATE_CARD.items():
        out = price.output_per_token
        out_text = format_per_token(out) if out is not None else "0"
        key = f'"{model}":'
        lines.append(
            f"    {key.ljust(width)}({format_per_token(price.input_per_token)}, {out_text}),"
        )
    lines += [
        "}",
        "",
        "# Conservative floor when a model is unknown: the "
        f"{DEFAULT_PRICING_MODEL} input rate.",
        f"DEFAULT_INPUT_COST_PER_TOKEN = {format_per_token(default_input_cost_per_token())}",
        "",
        "# Batch API headline discount vs synchronous calls.",
        f"BATCH_API_DISCOUNT = {BATCH_API_DISCOUNT}",
        "",
    ]
    return "\n".join(lines)


def render_typescript() -> str:
    """Per-1M pricing table for the dashboard."""
    width = _aligned([f"'{k}':" for k in RATE_CARD])
    lines = [
        "/**",
        " * GENERATED FILE - DO NOT EDIT.",
        " *",
        f" * Rendered from {_BANNER_SOURCE} by",
        f" * `{_BANNER_CMD}`. Edit the rate card there and regenerate; CI runs",
        " * `--check` and fails on drift.",
        " *",
        " * Prices are USD per 1,000,000 tokens.",
        " */",
        "",
        "export interface ModelPricing {",
        "  label: string;",
        "  input_per_1m: number;",
        "  output_per_1m?: number;",
        "}",
        "",
        "export const MODEL_PRICING: Record<string, ModelPricing> = {",
    ]
    for model, price in RATE_CARD.items():
        key = f"'{model}':"
        body = f"{{ label: '{price.label}', input_per_1m: {price.input_per_1m}"
        if price.output_per_1m is not None:
            body += f", output_per_1m: {price.output_per_1m}"
        body += " },"
        lines.append(f"  {key.ljust(width)}{body}")
    lines += [
        "};",
        "",
        "/** Batch API headline discount vs synchronous calls. */",
        f"export const BATCH_API_DISCOUNT = {BATCH_API_DISCOUNT};",
        "",
    ]
    return "\n".join(lines)


RENDERERS = {
    "aie-pricing": render_python,
    "dashboard-pricing": render_typescript,
}
