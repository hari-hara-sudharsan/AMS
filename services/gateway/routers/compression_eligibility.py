"""Compression eligibility logic for OPT-03 wave 2.

Determines whether a prompt should be compressed based on:
  1. Prompt size (>2000 tokens)
  2. Cost per token (cost_per_token_ytd > threshold)
  3. Eval gate clearance (aep_eval_cleared flag from CP)

This module provides the decision logic separate from the hook handler
so it can be unit-tested independently.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

# D-11: Compression trigger thresholds
COMPRESSION_TOKEN_THRESHOLD = 2000  # Compress prompts > 2000 tokens
COMPRESSION_COST_THRESHOLD = 0.000001  # $0.000001 per token (1e-6)


class CompressionEligibility:
    """Determine if a prompt should be compressed.

    Rules:
      1. Prompt > 2000 tokens OR cost_per_token > threshold → eligible
      2. Eval gate must be cleared (aep_eval_cleared == True)
      3. If feature is in skip list (e.g., system prompts), skip
    """

    def __init__(
        self,
        token_threshold: int = COMPRESSION_TOKEN_THRESHOLD,
        cost_threshold: float = COMPRESSION_COST_THRESHOLD,
        skip_features: Optional[set[str]] = None,
    ):
        """Initialize eligibility checker.

        Args:
            token_threshold: Compress prompts > this many tokens
            cost_threshold: Compress if cost_per_token > this amount
            skip_features: Set of feature names to never compress
        """
        self.token_threshold = token_threshold
        self.cost_threshold = cost_threshold
        self.skip_features = skip_features or {"system", "admin"}

    def is_eligible(
        self,
        prompt_token_count: int,
        cost_per_token_ytd: Optional[float] = None,
        feature: Optional[str] = None,
        eval_cleared: bool = False,
    ) -> tuple[bool, str]:
        """Check if prompt is eligible for compression.

        Args:
            prompt_token_count: Number of tokens in prompt
            cost_per_token_ytd: Average cost per token year-to-date
            feature: Feature name (e.g., "search", "summarize")
            eval_cleared: Whether eval gate has been passed

        Returns:
            (eligible: bool, reason: str) — reason explains decision
        """
        # Guard 1: Eval gate must be cleared (D-08 non-negotiable)
        if not eval_cleared:
            return False, "eval_gate_not_cleared"

        # Guard 2: Skip feature list
        if feature and feature in self.skip_features:
            return False, f"feature_in_skip_list: {feature}"

        # Rule 1: Token size check
        if prompt_token_count > self.token_threshold:
            return True, f"token_count_exceeds_threshold: {prompt_token_count} > {self.token_threshold}"

        # Rule 2: Cost check (only if cost_per_token is provided)
        if cost_per_token_ytd is not None and cost_per_token_ytd > self.cost_threshold:
            return True, f"cost_per_token_exceeds_threshold: {cost_per_token_ytd} > {self.cost_threshold}"

        # Neither condition met
        return False, "no_compression_trigger_met"
