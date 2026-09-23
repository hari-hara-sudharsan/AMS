"""SQLAlchemy 2.x ORM models for all 7 AEP Postgres control-state tables (§4.3).

Table creation order (FK dependency, also Alembic migration order):
  1. tenants
  2. projects  (FK -> tenants.id)
  3. api_keys, budgets, policies, routing_tables, action_items  (FK -> projects.id)

IMPORTANT: This file MUST be imported in Alembic env.py BEFORE Base.metadata is read.
Without this import, alembic autogenerate produces empty migrations (RESEARCH.md Pitfall 2).
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy import UniqueConstraint
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(AsyncAttrs, DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE")
    )
    key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)



class Budget(Base):
    __tablename__ = "budgets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    scope_type: Mapped[str] = mapped_column(Text, nullable=False)
    scope_value: Mapped[str] = mapped_column(Text, nullable=False)
    limit_usd: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    period: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'block'"))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    rego: Mapped[Optional[str]] = mapped_column(Text)
    version: Mapped[Optional[int]] = mapped_column(Integer)
    active: Mapped[Optional[bool]] = mapped_column(Boolean)


class RoutingTable(Base):
    __tablename__ = "routing_tables"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    version: Mapped[Optional[int]] = mapped_column(Integer)
    payload: Mapped[Optional[dict]] = mapped_column(JSONB)
    active: Mapped[Optional[bool]] = mapped_column(Boolean, server_default=text("false"))
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("project_id", "key", name="uq_agents_project_key"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    key: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text)
    model: Mapped[Optional[str]] = mapped_column(Text)
    roi_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    roi_human_minutes_per_task: Mapped[Optional[float]] = mapped_column(Float)
    roi_market_hourly_rate: Mapped[Optional[float]] = mapped_column(Float)
    roi_market_currency: Mapped[Optional[str]] = mapped_column(Text)
    roi_human_role: Mapped[Optional[str]] = mapped_column(Text)
    roi_geography: Mapped[Optional[str]] = mapped_column(Text)
    roi_confidence: Mapped[Optional[float]] = mapped_column(Float)
    roi_evidence: Mapped[Optional[dict]] = mapped_column(JSONB)
    roi_error: Mapped[Optional[str]] = mapped_column(Text)
    roi_evaluated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class FeatureCacheSettings(Base):
    __tablename__ = "feature_cache_settings"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    feature: Mapped[str] = mapped_column(Text, nullable=False, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    similarity_threshold: Mapped[Optional[float]] = mapped_column(
        Float(), server_default=text("0.92")
    )
    ttl: Mapped[Optional[int]] = mapped_column(Integer, server_default=text("3600"))
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class FeatureCompressionSettings(Base):
    __tablename__ = "feature_compression_settings"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    feature: Mapped[str] = mapped_column(Text, nullable=False, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    # SHA-256 of the system prompt the compression was evaluated/applied against
    # (migration 0014). AIE compares this to re-trigger on prompt change.
    prompt_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class FeatureModelOverride(Base):
    __tablename__ = "feature_model_overrides"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    feature: Mapped[str] = mapped_column(Text, nullable=False, primary_key=True)
    override_model: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    # Hash of the usage pattern the downgrade was evaluated against (migration 0014).
    usage_hash: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class ActionItemHistory(Base):
    __tablename__ = "action_item_history"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    action_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("action_items.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    feature: Mapped[Optional[str]] = mapped_column(Text)
    from_status: Mapped[str] = mapped_column(Text, nullable=False)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    changed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    payload: Mapped[Optional[dict]] = mapped_column(JSONB)
    scope: Mapped[Optional[dict]] = mapped_column(JSONB)


class ActionItem(Base):
    __tablename__ = "action_items"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[Optional[dict]] = mapped_column(JSONB)
    scope_hash: Mapped[Optional[str]] = mapped_column(Text)
    est_savings_usd_yr: Mapped[Optional[float]] = mapped_column(Numeric(14, 2))
    quality_risk: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'open'"))
    payload: Mapped[Optional[dict]] = mapped_column(JSONB)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class DiscoveredAgent(Base):
    """Fingerprint→tags mapping produced by the AIE agent-discovery job (ADR-0014).

    One row per normalized-system-prompt fingerprint. AIE writes rows directly
    (same pattern as action_items); CP owns the migration and read endpoints.
    Not gateway config — no LiteLLM push, no eval gate.
    """

    __tablename__ = "discovered_agents"

    fingerprint: Mapped[str] = mapped_column(Text, primary_key=True)
    project_key: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[dict] = mapped_column(JSONB, nullable=False)
    environment: Mapped[Optional[str]] = mapped_column(Text)
    confidence: Mapped[Optional[float]] = mapped_column(Float())
    tag_provenance: Mapped[Optional[dict]] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'heuristic'"))
    sample_trace_ids: Mapped[Optional[list]] = mapped_column(JSONB)
    sample_system_prompt: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    # Review gating (migration 0023): auto-classified rows surface in the
    # dashboard banner until accepted/renamed; manual rows are born reviewed.
    reviewed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Set on rename-with-traffic; AIE job force-replaces trace tags, then clears.
    needs_backfill: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    first_seen: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_seen: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class PlaygroundWorkflow(Base):
    """User-saved playground workflows ("Upload your agent").

    App state for the dashboard playground — NOT gateway config, so no LiteLLM
    push and no eval gate apply here. Global scope (no project FK): every
    dashboard user sees every saved workflow. ``doc`` holds the full normalized
    agent document (project, tags, agents, hand-offs, sample request) verbatim.
    """

    __tablename__ = "playground_workflows"

    storage_id: Mapped[str] = mapped_column(Text, primary_key=True)
    project: Mapped[str] = mapped_column(Text, nullable=False)
    doc: Mapped[dict] = mapped_column(JSONB, nullable=False)
    saved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
