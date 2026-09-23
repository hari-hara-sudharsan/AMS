"""Pydantic v2 request/response schemas for the Control Plane API.

All schemas use BaseModel (not ORM models directly) to keep API shape
independent of DB schema — allows additive DB changes without breaking callers.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, field_validator


# --- Budget schemas ---

class BudgetCreateRequest(BaseModel):
    project_id: uuid.UUID
    scope_type: str           # 'team'|'feature'|'env'|'agent'|'project'
    scope_value: str
    limit_usd: float
    period: str               # 'day'|'week'|'month'
    action: str = "block"


class BudgetResponse(BaseModel):
    id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    scope_type: str
    scope_value: str
    limit_usd: float
    period: str
    action: str
    status: str               # 'applied' | 'warn'


# --- Routing table schemas ---

class RoutingTableCreateRequest(BaseModel):
    project_id: uuid.UUID
    payload: dict[str, Any]   # LiteLLM /model/new or /model/update payload


class RoutingTableResponse(BaseModel):
    id: uuid.UUID
    project_id: Optional[uuid.UUID] = None
    version: int
    payload: dict[str, Any]
    active: bool
    applied_at: Optional[datetime] = None
    status: str               # 'applied'


class RevertResponse(BaseModel):
    id: uuid.UUID
    version: int
    status: str               # 'reverted'


# --- Cache toggle schemas ---

class CacheToggleRequest(BaseModel):
    # project_id + feature are REQUIRED: feature_cache_settings is keyed
    # (project_id, feature), and the gateway scopes its cache enrolment by
    # "<project_key>:<feature>". Without them the toggle could only be applied
    # globally, which changed cache behaviour for every tenant at once.
    project_id: uuid.UUID
    feature: str
    enabled: bool
    similarity_threshold: Optional[float] = None
    ttl: Optional[int] = None   # seconds

    @field_validator("feature")
    @classmethod
    def _feature_not_blank(cls, v: str) -> str:
        # An empty feature yields the gateway key "<project>:" which never matches
        # a real request, so the toggle would report success and do nothing.
        if not v or not v.strip():
            raise ValueError("feature must be a non-empty string")
        return v.strip()


class CacheToggleResponse(BaseModel):
    status: str
    enabled: bool
    feature: str


# --- Compression toggle schemas (OPT-03) ---

class CompressionToggleRequest(BaseModel):
    project_id: uuid.UUID
    feature: str
    enabled: bool

    @field_validator("feature")
    @classmethod
    def _feature_not_blank(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("feature must be a non-empty string")
        return v.strip()


class CompressionToggleResponse(BaseModel):
    status: str      # "applied"
    enabled: bool
    feature: str




# --- Virtual key schemas (GW-02-api) ---

class VirtualKeyCreateRequest(BaseModel):
    max_budget: float
    budget_duration: str      # '1d', '7d', '30d'
    tags: list[str] = []


class VirtualKeyCreateResponse(BaseModel):
    virtual_key: str          # the LiteLLM sk-... key
    max_budget: float
    budget_duration: str


# --- Action item schemas (CP-03) ---

class ApplyActionItemResponse(BaseModel):
    id: uuid.UUID
    status: str               # 'applied'
    litellm_response: Optional[dict[str, Any]] = None
    warn: Optional[str] = None  # set when X-AEP-Warn is triggered


class RevertActionItemResponse(BaseModel):
    id: uuid.UUID
    status: str               # 'reverted'
    warn: Optional[str] = None
