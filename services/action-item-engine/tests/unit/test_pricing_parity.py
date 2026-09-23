"""Parity test: the committed generated pricing table must match the rate card.

Before ADR-0010 this test regex-parsed ``apps/dashboard/lib/modelPricing.ts`` and
compared it to a second hand-maintained Python table. Both tables are now rendered
from one rate card in ``packages/ae-contracts/ae_contracts/pricing.py``, so the
meaningful assertion changed: the artifact committed into this service must still
be in sync with the source it was generated from.

``scripts/sync_contracts.py --check`` enforces the same thing repo-wide in CI; this
test catches it inside the service suite, which is what most people run locally.

When ``packages/ae-contracts`` is absent (the service Docker build context is
``./services/action-item-engine`` only — ADR-0010 section 6), the test skips: the
generated file is committed and self-sufficient at runtime.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from rules._pricing import DEFAULT_INPUT_COST_PER_TOKEN, MODEL_PRICING

# Prices are 2-decimal dollars per 1M tokens; compare per-token with room for
# binary float representation only.
_TOL = 1e-15


def _find_contracts_pkg() -> Path | None:
    """Locate packages/ae-contracts by walking up to the repo root."""
    rel = Path("packages") / "ae-contracts"
    for parent in Path(__file__).resolve().parents:
        candidate = parent / rel
        if (candidate / "ae_contracts" / "pricing.py").exists():
            return candidate
    return None


@pytest.fixture(scope="module")
def rate_card():
    pkg = _find_contracts_pkg()
    if pkg is None:
        pytest.skip("packages/ae-contracts not present (Docker image context)")
    if str(pkg) not in sys.path:
        sys.path.insert(0, str(pkg))
    from ae_contracts.pricing import RATE_CARD

    return RATE_CARD


def test_generated_table_covers_exactly_the_rate_card(rate_card):
    assert set(MODEL_PRICING) == set(rate_card), (
        "generated table and rate card disagree on which models exist; "
        "run `python scripts/sync_contracts.py`"
    )


def test_generated_prices_match_the_rate_card(rate_card):
    mismatches: list[str] = []
    for model, price in rate_card.items():
        gen_in, gen_out = MODEL_PRICING[model]
        want_in = float(price.input_per_token)
        want_out = float(price.output_per_token) if price.output_per_token is not None else 0.0
        if abs(gen_in - want_in) > _TOL:
            mismatches.append(f"{model} input: generated={gen_in} rate_card={want_in}")
        if abs(gen_out - want_out) > _TOL:
            mismatches.append(f"{model} output: generated={gen_out} rate_card={want_out}")

    assert not mismatches, (
        "generated pricing is stale vs the rate card:\n"
        + "\n".join(mismatches)
        + "\nrun `python scripts/sync_contracts.py`"
    )


def test_default_floor_is_the_cheapest_tier(rate_card):
    """The unknown-model floor must stay the cheapest input rate, or savings inflate."""
    cheapest = min(float(p.input_per_token) for p in rate_card.values())
    assert abs(DEFAULT_INPUT_COST_PER_TOKEN - cheapest) <= _TOL, (
        f"DEFAULT_INPUT_COST_PER_TOKEN={DEFAULT_INPUT_COST_PER_TOKEN} is not the "
        f"cheapest rate ({cheapest}); unknown models would be overpriced and "
        "compression/downgrade savings overstated"
    )
