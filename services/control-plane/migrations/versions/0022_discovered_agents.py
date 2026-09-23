"""Discovered agents: fingerprint→tags mapping for no-SDK trace-based attribution.

Stores the output of the AIE agent-discovery job (ADR-0014): each row maps a
normalized-system-prompt fingerprint to the six inferred ``ae.*`` tags so the
classification is computed once, backfilled onto Langfuse traces, and served to
the gateway discovery-stamp hook (via GET /discovery/fingerprints) for
real-time tagging of future no-SDK traffic.

App/control state only — NOT gateway config, so no LiteLLM push and no eval
gate (attribution is not a cost lever). AIE writes rows directly (same pattern
as action_items); Control Plane owns the migration (ADR-0003) and read
endpoints.

Revision ID: 0022
Revises: 0021 (session_grouping_index)
Create Date: 2026-07-17
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovered_agents",
        # SHA-256 hex of the normalized system prompt (fallback signal for
        # promptless traffic) — one fingerprint == one agent.
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("project_key", sa.Text(), nullable=False),
        # Full six-tag dict {"ae.project": ..., ..., "ae.agent_name": ...}.
        sa.Column("tags", JSONB(), nullable=False),
        # Denormalized for cheap filtering; also present inside tags.
        sa.Column("environment", sa.Text(), nullable=True),
        # Overall classification confidence (min of per-tag confidences).
        sa.Column("confidence", sa.Float(), nullable=True),
        # Per-tag provenance {"ae.team": {"source": "llm", "confidence": 0.8}, ...}.
        sa.Column("tag_provenance", JSONB(), nullable=True),
        # 'heuristic' | 'llm' | 'mixed'
        sa.Column("source", sa.Text(), nullable=False, server_default=sa.text("'heuristic'")),
        sa.Column("sample_trace_ids", JSONB(), nullable=True),
        sa.Column("sample_system_prompt", sa.Text(), nullable=True),
        # 'active' | 'retired' (soft-retire; discovery never deletes).
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'active'")),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("fingerprint"),
    )
    # Gateway sync + dashboard listing filter by project; RLS is INERT in v0.2
    # so every query must filter project_key explicitly.
    op.create_index("ix_discovered_agents_project_key", "discovered_agents", ["project_key"])


def downgrade() -> None:
    op.drop_index("ix_discovered_agents_project_key", table_name="discovered_agents")
    op.drop_table("discovered_agents")
