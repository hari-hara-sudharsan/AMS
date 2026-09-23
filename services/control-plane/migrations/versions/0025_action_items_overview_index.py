"""Index compact overview action-item reads by status and recency."""
from __future__ import annotations

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Covers the all-project summary and avoids sorting every historical item.
    op.execute(
        "CREATE INDEX IF NOT EXISTS action_items_open_created_idx "
        "ON action_items (created_at DESC) WHERE status = 'open'"
    )
    # Covers a project-scoped Overview snapshot.
    op.execute(
        "CREATE INDEX IF NOT EXISTS action_items_project_open_created_idx "
        "ON action_items (project_id, created_at DESC) WHERE status = 'open'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS action_items_project_open_created_idx")
    op.execute("DROP INDEX IF EXISTS action_items_open_created_idx")
