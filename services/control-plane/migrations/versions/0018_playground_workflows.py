"""Playground workflows: durable storage for dashboard "Upload your agent" docs.

Replaces the previous browser-localStorage persistence with a Postgres table so
saved workflows survive across browsers/devices. Global scope (no project FK) —
every dashboard user sees every saved workflow. This is app state, NOT gateway
config, so no LiteLLM push and no eval gate are involved.

Revision ID: 0018
Revises: 0017 (est_savings_backfill_mid)
Create Date: 2026-07-09
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "playground_workflows",
        sa.Column("storage_id", sa.Text(), nullable=False),
        sa.Column("project", sa.Text(), nullable=False),
        sa.Column("doc", JSONB(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("storage_id"),
    )
    # List query orders newest-first.
    op.create_index("ix_playground_workflows_saved_at", "playground_workflows", ["saved_at"])


def downgrade() -> None:
    op.drop_index("ix_playground_workflows_saved_at", table_name="playground_workflows")
    op.drop_table("playground_workflows")
