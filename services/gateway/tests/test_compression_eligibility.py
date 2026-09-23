"""Unit tests for compression eligibility logic (OPT-03 D-11, D-12).

Tests token threshold, cost threshold, eval gate, and skip list rules.
"""
from __future__ import annotations

import pytest

from gateway.routers.compression_eligibility import CompressionEligibility


class TestCompressionEligibility:
    """Test compression eligibility decision logic."""

    def test_eligibility_eval_gate_required(self):
        """Eval gate clearance is non-negotiable (CLAUDE.md tenet)."""
        checker = CompressionEligibility()

        # Even with large token count, eval gate blocks compression
        eligible, reason = checker.is_eligible(
            prompt_token_count=5000,
            eval_cleared=False,
        )
        assert eligible is False
        assert reason == "eval_gate_not_cleared"

    def test_eligibility_token_threshold_exceeds(self):
        """Compression triggered when token count exceeds threshold."""
        checker = CompressionEligibility(token_threshold=2000)

        eligible, reason = checker.is_eligible(
            prompt_token_count=2001,
            eval_cleared=True,
        )
        assert eligible is True
        assert "token_count_exceeds_threshold" in reason

    def test_eligibility_token_threshold_not_exceeds(self):
        """No compression when below token threshold."""
        checker = CompressionEligibility(token_threshold=2000)

        eligible, reason = checker.is_eligible(
            prompt_token_count=1999,
            eval_cleared=True,
        )
        assert eligible is False
        assert reason == "no_compression_trigger_met"

    def test_eligibility_token_threshold_boundary(self):
        """Token threshold is exclusive (> not >=)."""
        checker = CompressionEligibility(token_threshold=2000)

        # Exactly at threshold
        eligible, _ = checker.is_eligible(
            prompt_token_count=2000,
            eval_cleared=True,
        )
        assert eligible is False

        # One above threshold
        eligible, _ = checker.is_eligible(
            prompt_token_count=2001,
            eval_cleared=True,
        )
        assert eligible is True

    def test_eligibility_cost_threshold_exceeds(self):
        """Compression triggered when cost_per_token exceeds threshold."""
        checker = CompressionEligibility(cost_threshold=0.000001)

        eligible, reason = checker.is_eligible(
            prompt_token_count=100,
            cost_per_token_ytd=0.000002,
            eval_cleared=True,
        )
        assert eligible is True
        assert "cost_per_token_exceeds_threshold" in reason

    def test_eligibility_cost_threshold_not_exceeds(self):
        """No compression when below cost threshold."""
        checker = CompressionEligibility(cost_threshold=0.000001)

        eligible, reason = checker.is_eligible(
            prompt_token_count=100,
            cost_per_token_ytd=0.0000005,
            eval_cleared=True,
        )
        assert eligible is False
        assert reason == "no_compression_trigger_met"

    def test_eligibility_either_condition_triggers(self):
        """Either token OR cost condition triggers compression."""
        checker = CompressionEligibility(
            token_threshold=2000, cost_threshold=0.000001
        )

        # Token condition alone
        eligible, _ = checker.is_eligible(
            prompt_token_count=2500,
            cost_per_token_ytd=0.0000001,
            eval_cleared=True,
        )
        assert eligible is True

        # Cost condition alone
        eligible, _ = checker.is_eligible(
            prompt_token_count=100,
            cost_per_token_ytd=0.000002,
            eval_cleared=True,
        )
        assert eligible is True

    def test_eligibility_skip_list(self):
        """Features in skip list are never compressed."""
        checker = CompressionEligibility(skip_features={"system", "admin"})

        eligible, reason = checker.is_eligible(
            prompt_token_count=5000,
            feature="admin",
            eval_cleared=True,
        )
        assert eligible is False
        assert "feature_in_skip_list" in reason

    def test_eligibility_skip_list_default(self):
        """Default skip list includes system and admin."""
        checker = CompressionEligibility()

        for feature in ["system", "admin"]:
            eligible, _ = checker.is_eligible(
                prompt_token_count=5000,
                feature=feature,
                eval_cleared=True,
            )
            assert eligible is False

    def test_eligibility_skip_list_not_in_list(self):
        """Features not in skip list are eligible if other conditions met."""
        checker = CompressionEligibility(skip_features={"admin"})

        eligible, _ = checker.is_eligible(
            prompt_token_count=2500,
            feature="search",
            eval_cleared=True,
        )
        assert eligible is True

    def test_eligibility_cost_none_treated_as_miss(self):
        """When cost_per_token is None, only token threshold considered."""
        checker = CompressionEligibility(token_threshold=2000)

        eligible, reason = checker.is_eligible(
            prompt_token_count=100,
            cost_per_token_ytd=None,
            eval_cleared=True,
        )
        assert eligible is False
        assert reason == "no_compression_trigger_met"

    def test_eligibility_custom_thresholds(self):
        """Custom thresholds are respected."""
        checker = CompressionEligibility(
            token_threshold=5000,
            cost_threshold=0.00001,
        )

        # Below custom token threshold
        eligible, _ = checker.is_eligible(
            prompt_token_count=4999,
            eval_cleared=True,
        )
        assert eligible is False

        # Above custom token threshold
        eligible, _ = checker.is_eligible(
            prompt_token_count=5001,
            eval_cleared=True,
        )
        assert eligible is True

    def test_eligibility_reason_messages(self):
        """Reason messages are descriptive."""
        checker = CompressionEligibility(token_threshold=2000)

        _, reason = checker.is_eligible(
            prompt_token_count=2500,
            eval_cleared=True,
        )
        assert "2500" in reason  # Includes actual token count
        assert "2000" in reason  # Includes threshold

    def test_eligibility_all_guards_must_pass(self):
        """All guards must pass for compression."""
        checker = CompressionEligibility(skip_features={"system"})

        # Eval gate failed + skip list failed
        eligible, reason = checker.is_eligible(
            prompt_token_count=5000,
            feature="system",
            eval_cleared=False,
        )
        # Eval gate is checked first
        assert eligible is False
        assert "eval_gate_not_cleared" in reason

        # Feature skip check happens after eval gate
        eligible, reason = checker.is_eligible(
            prompt_token_count=5000,
            feature="system",
            eval_cleared=True,
        )
        assert eligible is False
        assert "feature_in_skip_list" in reason
