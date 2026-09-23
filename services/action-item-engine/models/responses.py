"""Pydantic v2 REST response models for the Action-Item Engine API."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class ActionItemRow(BaseModel):
    """Single action item as returned from Postgres."""

    id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    kind: str
    scope: dict
    est_savings_usd_yr: Optional[float] = None
    quality_risk: str
    status: str
    payload: dict
    created_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None


class ActionItemListResponse(BaseModel):
    """GET /action-items response envelope."""

    items: list[ActionItemRow]
    total: int


class ActionItemDetail(ActionItemRow):
    """GET /action-items/{id} response — includes computed rationale."""

    rationale: Optional[str] = None
    required_score_name: Optional[str] = None


class ApplyResult(BaseModel):
    """POST /action-items/{id}/apply response.

    On success: status='applied', eval_status/required_score/threshold = None.
    On eval gate block (HTTP 422): these fields are set in the HTTPException detail.
    """

    id: uuid.UUID
    status: str
    eval_status: Optional[str] = None
    required_score: Optional[str] = None
    threshold: Optional[float] = None
    # Surfaced from the Control Plane when the item was recorded as applied but
    # the live gateway push did not happen (managed gateway rejected/unreachable).
    # The dashboard renders this so an un-pushed optimization is never shown as
    # silently live. See B7.
    warn: Optional[str] = None
