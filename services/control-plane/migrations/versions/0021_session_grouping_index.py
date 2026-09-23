"""Session grouping index for multi-agent network-run cost aggregation.

Revision ID: 0021
Revises: 0019 (lossless_cache_shape)
Create Date: 2026-07-15

NOTE: revision id 0021 was chosen (skipping 0020) because a sibling branch
(no-SDK manifest attribution, ADR-0012) already carries a migration `0020`
(agent_manifests). If both branches merge, add an alembic merge revision or
re-parent this one onto 0020.

Why
---
The SDK now emits a shared ``session_id`` across all sub-agent tasks of one
multi-agent network run (``ae.task(session_id=...)``; ADK auto-defaults to the
invocation_id). Economics' new ``/metrics/cost-per-session`` endpoint groups
``llm_call_facts`` rows by session to answer "what did one whole network run
cost?", scoped as always by ``WHERE project_key = ? AND start_time >= ? AND
start_time < ?``.

The session key mirrors the ``_TASK_KEY`` fallback-chain style used by every
task-level query (read_model_sessions.py): prefer the ``ae.session_id``
request tag (survives LiteLLM's metadata handling, same rationale as
``ae.task_id`` in migration 0016), then the native ``session_id`` column, then
degrade to the task key — legacy rows (where session_id == task_id) behave as
one-task sessions.

Index shape matches 0016's task-key index: composite
``(project_key, start_time, <session-key expression>)`` so the planner serves
the equality+range with the leading columns and reads the materialised session
key out of the index instead of re-evaluating COALESCE/JSON extraction per
row. All functions in the expression are IMMUTABLE, so the functional index is
legal.

Additive only: the ``session_id`` column has existed since migration 0007 —
this adds ONLY an index. ``CREATE INDEX IF NOT EXISTS`` via ``op.execute``
(house style for expression DDL) so re-runs and hand-created indexes are safe.
"""
from __future__ import annotations

from alembic import op

revision = "0021"
down_revision = "0019"
branch_labels = None
depends_on = None


# Canonical session-key expression — MUST stay byte-for-byte equivalent
# (whitespace aside) to economics' ``_SESSION_KEY`` in read_model_sessions.py.
_SESSION_KEY_EXPR = (
    "COALESCE(NULLIF(request_tags->>'ae.session_id',''), "
    "NULLIF(session_id,''), "
    "NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)

_IDX_SESSION_KEY = "ix_llm_call_facts_project_time_sessionkey"


def upgrade() -> None:
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {_IDX_SESSION_KEY} "
        f"ON llm_call_facts (project_key, start_time, ({_SESSION_KEY_EXPR}))"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {_IDX_SESSION_KEY}")
