"""Add feature_cache_settings table for per-feature semantic cache opt-in.

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-24
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feature_cache_settings",
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("similarity_threshold", sa.Float(), server_default=sa.text("0.92")),
        sa.Column("ttl", sa.Integer(), server_default=sa.text("3600")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id", "feature"),
    )


def downgrade() -> None:
    op.drop_table("feature_cache_settings")
