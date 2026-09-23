"""Tests for the canonical rate card and its renderers."""
from __future__ import annotations

import ast
from decimal import Decimal

import pytest

from ae_contracts.codegen import ARTIFACTS, RENDERERS, render_python, render_typescript
from ae_contracts.pricing import (
    DEFAULT_PRICING_MODEL,
    RATE_CARD,
    default_input_cost_per_token,
    format_per_token,
)


def test_rate_card_is_not_empty():
    assert RATE_CARD


def test_every_price_parses_as_a_positive_decimal():
    for model, price in RATE_CARD.items():
        assert Decimal(price.input_per_1m) > 0, f"{model} input must be positive"
        if price.output_per_1m is not None:
            assert Decimal(price.output_per_1m) > 0, f"{model} output must be positive"
        assert price.label, f"{model} needs a display label"


def test_output_is_never_cheaper_than_input():
    """Every vendor charges at least as much for output as input; a flip means a typo."""
    for model, price in RATE_CARD.items():
        if price.output_per_1m is None:
            continue
        assert Decimal(price.output_per_1m) >= Decimal(price.input_per_1m), (
            f"{model} output ({price.output_per_1m}) cheaper than input "
            f"({price.input_per_1m}) — likely transposed"
        )


def test_default_pricing_model_exists_and_is_cheapest():
    assert DEFAULT_PRICING_MODEL in RATE_CARD
    cheapest = min(p.input_per_token for p in RATE_CARD.values())
    assert default_input_cost_per_token() == cheapest


@pytest.mark.parametrize(
    ("per_1m", "expected"),
    [
        ("5.00", "0.000005"),
        ("15.00", "0.000015"),
        ("2.50", "0.0000025"),
        ("10.00", "0.00001"),
        ("0.15", "0.00000015"),
        ("0.60", "0.0000006"),
        ("0.80", "0.0000008"),
        ("75.00", "0.000075"),
    ],
)
def test_per_token_formatting_is_fixed_point(per_1m, expected):
    """Guards against Decimal emitting scientific notation into generated source."""
    value = Decimal(per_1m) / Decimal("1000000")
    assert format_per_token(value) == expected


def test_aliases_sharing_a_deployment_share_a_price():
    """tier-* aliases, bare names and azure/-prefixed names must not diverge."""
    groups = {
        "sol": ["tier-high", "sol", "gpt-5.6-sol", "azure/gpt-5.6-sol"],
        "terra": ["tier-mid", "terra", "gpt-5.6-terra", "azure/gpt-5.6-terra"],
        "luna": ["tier-low", "luna", "gpt-5.6-luna", "azure/gpt-5.6-luna"],
    }
    for deployment, aliases in groups.items():
        prices = {
            (RATE_CARD[a].input_per_1m, RATE_CARD[a].output_per_1m)
            for a in aliases
            if a in RATE_CARD
        }
        assert len(prices) == 1, f"{deployment} aliases disagree on price: {prices}"


def test_rendered_python_is_valid_syntax_and_round_trips():
    source = render_python()
    module = ast.parse(source)  # raises on invalid syntax
    assert module.body

    namespace: dict = {}
    exec(compile(source, "<generated>", "exec"), namespace)  # noqa: S102
    table = namespace["MODEL_PRICING"]
    assert set(table) == set(RATE_CARD)
    for model, price in RATE_CARD.items():
        assert table[model][0] == pytest.approx(float(price.input_per_token))


def test_rendered_python_has_no_scientific_notation():
    """Only inspect the numeric values.

    Prose ("ae-contracts") and model keys ("claude-sonnet-4-6") both contain "e-",
    so match on the right-hand side of each entry only.
    """
    offenders = []
    for line in render_python().splitlines():
        if not line.startswith('    "'):
            continue
        _, _, value = line.partition('": ')
        if "e-" in value.lower():
            offenders.append(line)
    assert not offenders, f"scientific notation leaked into generated source: {offenders}"


def test_rendered_typescript_mentions_every_model():
    ts = render_typescript()
    for model in RATE_CARD:
        assert f"'{model}':" in ts, f"{model} missing from generated TypeScript"


def test_rendered_artifacts_carry_a_do_not_edit_banner():
    for renderer in RENDERERS.values():
        assert "DO NOT EDIT" in renderer()


def test_every_artifact_has_a_renderer():
    assert set(ARTIFACTS) == set(RENDERERS)
