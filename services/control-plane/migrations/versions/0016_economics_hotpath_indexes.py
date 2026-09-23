"""Economics read-model hot-path indexes: task-key grouping + compression-stats partial.

Revision ID: 0016
Revises: 0015 (ingestion_checkpoint)
Create Date: 2026-07-02

Why these two indexes
---------------------
The economics service's Postgres read model (the dashboard hot path) hammers
``llm_call_facts`` with two query shapes that today have no supporting index and
force sequential scans + per-row JSON extraction:

1. **Per-TASK aggregation.** Cost-per-task, tag-coverage, per-day/histogram task
   counts and the attribution page all collapse per-call fact rows into
   Langfuse-trace-equivalent TASKS by grouping on this exact expression
   (``read_model_metrics.py``/``read_model_attribution.py``, the ``_TASK_KEY``
   constant, used 6+ times):

       COALESCE(NULLIF(request_tags->>'ae.task_id',''), NULLIF(task_id,''), source_request_id)

   Every one of those queries is scoped ``WHERE project_key = ? AND start_time
   >= ? AND start_time < ?`` then ``GROUP BY 1`` (the task key). We index the
   composite ``(project_key, start_time, <task-key expression>)`` so the planner
   can (a) satisfy the ``project_key`` equality + ``start_time`` range with a
   leading b-tree scan and (b) read the pre-materialised task-key straight out of
   the index instead of re-evaluating the COALESCE/NULLIF/``->>`` JSON extraction
   per row. ``request_tags`` is JSONB (migration 0007), so ``->>`` is used
   directly. The full COALESCE is composed only of IMMUTABLE functions
   (COALESCE, NULLIF, ``->>``), so it is legal in a functional index. We index
   the WHOLE task-key expression (not just ``request_tags->>'ae.task_id'``)
   because that is the literal GROUP BY key and materialising the fallback chain
   is what removes the per-row recompute cost; the composite is not sorted by the
   task key (start_time sits between), so this is a lookup/covering aid for the
   grouping key rather than a sort-elimination index — that trade is correct
   here because the dominant cost is the range scan + JSON extraction, not the
   final group sort.

2. **Compression-stats overview.** The overview compression panel filters facts
   that carry compression counters. The economics agent is replacing the old
   non-sargable ``metadata::text ILIKE '%compression%'`` scan with a precise
   predicate:

       metadata->>'aep_compression_tokens_saved' IS NOT NULL
       OR metadata->>'aep_sys_compression_tokens_saved' IS NOT NULL

   Compressed calls are a small fraction of all facts, so a PARTIAL index on
   ``(project_key, start_time)`` with that exact predicate is dramatically
   smaller than a full index and keeps write amplification tiny (only compressed
   rows land in it). ``metadata`` is JSONB (migration 0007), so the ``->>``
   predicate is used as-is with no cast.

Why b-tree/partial over a GIN on request_tags
----------------------------------------------
A GIN on ``request_tags`` would speed arbitrary ``->>`` containment lookups but
is expensive to maintain on every insert (facts are write-heavy, ingested
continuously) and does nothing for the ``(project_key, start_time)`` range that
actually bounds these scans. Targeted b-tree + partial expression indexes serve
the real query shapes at a fraction of the write cost, so we prefer them.

Additive only: no table/column drops, no renames. Uses ``CREATE INDEX IF NOT
EXISTS`` (matching the house use of ``op.execute`` for expression DDL) so the
migration is safe to re-run and safe if an operator hand-created either index.
"""
from __future__ import annotations

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


# Canonical task-key expression — MUST stay byte-for-byte equivalent (whitespace
# aside) to economics' ``_TASK_KEY`` in read_model_metrics.py / read_model_attribution.py.
_TASK_KEY_EXPR = (
    "COALESCE(NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)

_IDX_TASK_KEY = "ix_llm_call_facts_project_time_taskkey"
_IDX_COMPRESSION = "ix_llm_call_facts_compression_proj_time"

_COMPRESSION_PREDICATE = (
    "(metadata->>'aep_compression_tokens_saved' IS NOT NULL "
    "OR metadata->>'aep_sys_compression_tokens_saved' IS NOT NULL)"
)


def upgrade() -> None:
    # 1. Per-TASK grouping: (project_key, start_time range) scan + materialised
    #    task-key so GROUP BY 1 never recomputes the COALESCE/JSON extraction.
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {_IDX_TASK_KEY} "
        f"ON llm_call_facts (project_key, start_time, ({_TASK_KEY_EXPR}))"
    )
    # 2. Compression-stats overview: small PARTIAL index over only compressed rows.
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {_IDX_COMPRESSION} "
        f"ON llm_call_facts (project_key, start_time) "
        f"WHERE {_COMPRESSION_PREDICATE}"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {_IDX_COMPRESSION}")
    op.execute(f"DROP INDEX IF EXISTS {_IDX_TASK_KEY}")
