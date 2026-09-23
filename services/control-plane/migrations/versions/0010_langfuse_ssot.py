"""Langfuse single-source-of-truth: scores read-model + attribution columns.

Revision ID: 0010
Revises: 0009 (action_items_unique_dedup)
Create Date: 2026-07-01

PII-safe-by-schema
------------------
``langfuse_scores`` intentionally OMITS any input/output/comment/rationale/
message column. Langfuse judge/eval scores frequently carry a free-text
``comment`` that echoes the model completion (the judge quotes what it graded),
so persisting it here would smuggle completion content — i.e. PII — into the
control plane. We therefore drop that content *by schema*: there is simply no
column for it to land in. ``string_value`` is reserved for CATEGORICAL labels
only ('pass'/'fail'/'toxic'), never free text.
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. langfuse_scores read-model. Mirrors llm_call_facts' idempotency style:
    #    surrogate uuid PK plus a UNIQUE natural key (source, source_score_id) so
    #    the P2 sync can upsert with ON CONFLICT (source, source_score_id) DO
    #    UPDATE. PII-safe-by-schema: NO input/output/comment/rationale/message
    #    column exists here — judge comments echo completions, so we drop that
    #    content by schema (no column for it to land in). string_value holds
    #    CATEGORICAL labels only, never free text.
    op.create_table(
        "langfuse_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False, server_default=sa.text("'langfuse'")),
        sa.Column("source_score_id", sa.Text(), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=True),
        sa.Column("observation_id", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("string_value", sa.Text(), nullable=True),
        sa.Column("data_type", sa.Text(), nullable=True),
        sa.Column("project_key", sa.Text(), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "source_score_id", name="uq_langfuse_scores_source_score"),
    )
    op.create_index("ix_langfuse_scores_project_time", "langfuse_scores", ["project_key", sa.text("timestamp DESC")])
    op.create_index("ix_langfuse_scores_trace", "langfuse_scores", ["trace_id"])
    op.create_index("ix_langfuse_scores_name_project", "langfuse_scores", ["name", "project_key"])

    # 2. Attribution gap G2: allow cost facts to be sliced by use-case and user
    #    segment. Nullable/additive — existing rows keep NULL until re-tagged.
    op.add_column("llm_call_facts", sa.Column("usecase", sa.Text(), nullable=True))
    op.add_column("llm_call_facts", sa.Column("user_segment", sa.Text(), nullable=True))
    op.create_index("ix_llm_call_facts_project_usecase_time", "llm_call_facts", ["project_key", "usecase", sa.text("start_time DESC")])
    op.create_index("ix_llm_call_facts_project_segment_time", "llm_call_facts", ["project_key", "user_segment", sa.text("start_time DESC")])

    # 3. One-time eval-gate freshness backfill (coordinates with todo p5). A new
    #    fail-closed freshness check reads payload->>'_eval_score_at'. Existing
    #    already-approved action_items carry '_eval_score' but predate the
    #    '_eval_score_at' timestamp, so without a value the fail-closed check
    #    would wrongly re-lock them. Stamp a canonical ISO-8601 UTC timestamp
    #    (now) so each such row gets exactly one grace window; the value is
    #    parseable by Python datetime.fromisoformat (e.g.
    #    '2026-07-01T18:12:56.706123+00:00').
    op.execute(sa.text(
        "UPDATE action_items "
        "SET payload = COALESCE(payload, '{}'::jsonb) || "
        "jsonb_build_object('_eval_score_at', to_char((now() AT TIME ZONE 'UTC'), 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"+00:00\"')) "
        "WHERE (payload ? '_eval_score') AND NOT (payload ? '_eval_score_at')"
    ))


def downgrade() -> None:
    # Reverse steps 2 and 1 in safe order (indexes -> columns -> table).
    op.drop_index("ix_llm_call_facts_project_segment_time", table_name="llm_call_facts")
    op.drop_index("ix_llm_call_facts_project_usecase_time", table_name="llm_call_facts")
    op.drop_column("llm_call_facts", "user_segment")
    op.drop_column("llm_call_facts", "usecase")

    op.drop_index("ix_langfuse_scores_name_project", table_name="langfuse_scores")
    op.drop_index("ix_langfuse_scores_trace", table_name="langfuse_scores")
    op.drop_index("ix_langfuse_scores_project_time", table_name="langfuse_scores")
    op.drop_table("langfuse_scores")

    # Step 3 (backfill) is intentionally NOT reversed: we cannot distinguish a
    # backfilled '_eval_score_at' from a genuine one written after this
    # migration, and a stale-but-present timestamp is harmless (the freshness
    # check simply treats it as an expired grace window). The backfilled
    # timestamps are therefore intentionally retained.
