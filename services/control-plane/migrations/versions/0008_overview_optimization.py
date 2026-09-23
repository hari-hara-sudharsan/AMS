"""Overview optimization: covering indexes for the hybrid tail-risk percentile query.

Revision ID: 0008
Revises: 0007
Create Date: 2026-06-24

The rollup-backed overview compute reads `llm_call_rollups_daily` for almost
everything. The ONE thing daily rollups cannot reproduce is the per-call spend
percentile (p50/p95/p99) used by tail-risk, so that single query still scans
`llm_call_facts`. These covering indexes make that scan index-only:

  - all-projects percentile: filter on start_time only
  - per-project percentile: filter on (project_key, start_time)

Both INCLUDE spend_usd so Postgres never touches the heap for the percentile.
Additive only: no table/column drops, no renames.
"""
from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # All-projects tail-risk percentile (WHERE start_time BETWEEN ...), index-only.
    op.create_index(
        "ix_llm_call_facts_start_time_spend",
        "llm_call_facts",
        ["start_time"],
        unique=False,
        postgresql_include=["spend_usd"],
    )
    # Per-project tail-risk percentile (WHERE project_key = ? AND start_time BETWEEN ...), index-only.
    op.create_index(
        "ix_llm_call_facts_proj_start_spend",
        "llm_call_facts",
        ["project_key", "start_time"],
        unique=False,
        postgresql_include=["spend_usd"],
    )


def downgrade() -> None:
    op.drop_index("ix_llm_call_facts_proj_start_spend", table_name="llm_call_facts")
    op.drop_index("ix_llm_call_facts_start_time_spend", table_name="llm_call_facts")
