"""Unit tests for reconciliation.reconcile (pure, no I/O).

Covers the LiteLLM-vs-Langfuse integrity comparison: token counts are the primary
integrity signal, spend is a secondary (price-map-drift-tolerant) signal, plus the
zero/null edge cases that must never raise.
"""
from __future__ import annotations

from reconciliation import reconcile


def _base(**overrides):
    args = dict(
        project_key="proj-a",
        litellm_spend=10.0,
        litellm_input_tokens=1000,
        litellm_output_tokens=500,
        litellm_count=20,
        langfuse_spend=10.0,
        langfuse_input_tokens=1000,
        langfuse_output_tokens=500,
        langfuse_count=20,
    )
    args.update(overrides)
    return args


def test_exact_match():
    r = reconcile(**_base())
    assert r["within_tolerance"] is True
    assert r["tokens_match"] is True
    assert r["count_match"] is True
    assert r["spend_within_tolerance"] is True
    assert r["breach_reason"] is None
    assert r["annotations"] == []
    assert r["litellm_tokens"] == 1500
    assert r["langfuse_tokens"] == 1500


def test_spend_drift_within_tolerance():
    # 3% spend drift, tokens+count identical -> integrity ok, no drift annotation.
    r = reconcile(**_base(langfuse_spend=10.3))
    assert r["within_tolerance"] is True
    assert r["spend_within_tolerance"] is True
    assert "PRICE_MAP_DRIFT" not in r["annotations"]
    assert r["breach_reason"] is None


def test_spend_drift_beyond_tolerance_tokens_match():
    # 20% spend drift but tokens+count match -> integrity still OK, annotate drift.
    r = reconcile(**_base(langfuse_spend=12.0))
    assert r["within_tolerance"] is True
    assert r["spend_within_tolerance"] is False
    assert "PRICE_MAP_DRIFT" in r["annotations"]
    assert r["breach_reason"] is None


def test_token_mismatch_breach():
    r = reconcile(**_base(langfuse_output_tokens=600))
    assert r["tokens_match"] is False
    assert r["within_tolerance"] is False
    assert r["breach_reason"] is not None
    assert r["token_abs_diff"] == 100


def test_count_mismatch_breach():
    r = reconcile(**_base(langfuse_count=19))
    assert r["count_match"] is False
    assert r["within_tolerance"] is False
    assert r["breach_reason"] == "count_mismatch"


def test_langfuse_unavailable():
    r = reconcile(**_base(
        langfuse_spend=None,
        langfuse_input_tokens=None,
        langfuse_output_tokens=None,
        langfuse_count=None,
    ))
    assert r["within_tolerance"] is None
    assert r["annotations"] == ["LANGFUSE_UNAVAILABLE"]
    assert r["breach_reason"] is None
    assert r["spend_abs_diff"] is None
    assert r["token_pct_diff"] is None
    assert r["langfuse_tokens"] is None


def test_zero_baseline_and_zero_langfuse():
    r = reconcile(
        project_key="proj-empty",
        litellm_spend=0.0,
        litellm_input_tokens=0,
        litellm_output_tokens=0,
        litellm_count=0,
        langfuse_spend=0.0,
        langfuse_input_tokens=0,
        langfuse_output_tokens=0,
        langfuse_count=0,
    )
    assert r["within_tolerance"] is True
    assert r["spend_pct_diff"] == 0.0
    assert r["token_pct_diff"] == 0.0
    assert r["breach_reason"] is None
    assert r["annotations"] == []


def test_zero_baseline_langfuse_nonzero():
    r = reconcile(
        project_key="proj-x",
        litellm_spend=0.0,
        litellm_input_tokens=0,
        litellm_output_tokens=0,
        litellm_count=0,
        langfuse_spend=5.0,
        langfuse_input_tokens=100,
        langfuse_output_tokens=50,
        langfuse_count=3,
    )
    assert r["tokens_match"] is False
    assert r["within_tolerance"] is False
    assert r["breach_reason"] == "litellm_zero_langfuse_nonzero"
    assert r["token_pct_diff"] is None
