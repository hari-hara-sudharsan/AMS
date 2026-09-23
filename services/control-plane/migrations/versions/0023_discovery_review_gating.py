"""Review gating for discovered agents (ADR-0015 addendum).

Auto-classified identities (source heuristic/llm) previously went live
silently — the operator never saw or approved the generated names. Two flags:

- ``reviewed``: false for auto-classified rows until the operator accepts or
  renames them in the dashboard (GET /discovery/pending surfaces unreviewed
  rows). Manual registrations are born reviewed.
- ``needs_backfill``: set when a review RENAMES an identity that already has
  traffic — the AIE discovery job force-replaces the ae.* tags on matched
  traces in its window and clears the flag.

Revision ID: 0023
Revises: 0022 (discovered_agents)
Create Date: 2026-07-21
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "discovered_agents",
        sa.Column(
            "reviewed", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column(
        "discovered_agents",
        sa.Column(
            "needs_backfill", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    # Existing manual registrations were explicitly operator-provided — born reviewed.
    op.execute("UPDATE discovered_agents SET reviewed = true WHERE source = 'manual'")


def downgrade() -> None:
    op.drop_column("discovered_agents", "needs_backfill")
    op.drop_column("discovered_agents", "reviewed")
