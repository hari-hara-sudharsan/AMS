"""Domain models for the AEP Action-Item Engine.

ActionItemCandidate: internal dataclass produced by rule evaluate_*() functions.
compute_scope_hash: stable MD5 hash for dedup (D-11).
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Union


def compute_scope_hash(scope: dict[str, Any]) -> str:
    """Stable MD5 of canonically-sorted JSON for dedup (D-11).

    Uses sort_keys=True and compact separators to ensure dict key order
    does not affect the hash.
    """
    canonical = json.dumps(scope, sort_keys=True, separators=(",", ":"))
    return hashlib.md5(canonical.encode()).hexdigest()


@dataclass
class ActionItemCandidate:
    """Internal representation produced by rule evaluate_*() functions.

    All fields required — rules must supply conservative est_savings_usd_yr
    per REQUIREMENTS.md §7.2 (low end of reduction band).
    """

    id: uuid.UUID
    project_id: Union[uuid.UUID, str]  # uuid.UUID after scheduler persist remap; str slug during rule eval
    kind: str                       # see REQUIREMENTS.md §7.1 rule catalog
    scope: dict[str, Any]           # {feature, usecase, model} per §4.3
    scope_hash: str                 # compute_scope_hash(scope)
    est_savings_usd_yr: float       # conservative; 0.0 when unknown
    quality_risk: str               # 'none' | 'eval_required' | 'high'
    payload: dict[str, Any]         # exact LiteLLM config change for Control Plane
    initial_status: str = "open"    # 'pending_eval' for eval_required kinds; 'open' otherwise
