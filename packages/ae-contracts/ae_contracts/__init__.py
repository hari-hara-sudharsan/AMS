"""ae-contracts — facts shared across AEP services, authored once.

Phase 1 of ADR-0010 ships the model rate card only. `tags`, `model_tiers`,
`rule_kinds`, and `eval_gate` are deliberately deferred until each has a real
consumer to rewire, so no contract is born as unused code.
"""
from .pricing import RATE_CARD, BATCH_API_DISCOUNT, ModelPrice

__all__ = ["RATE_CARD", "BATCH_API_DISCOUNT", "ModelPrice"]
