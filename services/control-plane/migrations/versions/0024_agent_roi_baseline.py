"""Persist LLM-generated human economics for registered agents."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("roi_status", sa.Text(), nullable=False, server_default=sa.text("'pending'")))
    op.add_column("agents", sa.Column("roi_human_minutes_per_task", sa.Float(), nullable=True))
    op.add_column("agents", sa.Column("roi_market_hourly_rate", sa.Float(), nullable=True))
    op.add_column("agents", sa.Column("roi_market_currency", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("roi_human_role", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("roi_geography", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("roi_confidence", sa.Float(), nullable=True))
    op.add_column("agents", sa.Column("roi_evidence", sa.JSON(), nullable=True))
    op.add_column("agents", sa.Column("roi_error", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("roi_evaluated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for name in ("roi_evaluated_at", "roi_error", "roi_evidence", "roi_confidence", "roi_geography", "roi_human_role", "roi_market_currency", "roi_market_hourly_rate", "roi_human_minutes_per_task", "roi_status"):
        op.drop_column("agents", name)
