"""Erase the earlier versions of memories that were forgotten.

Requirement 23.1: a forgotten memory is never used or shown again. Forgetting a
corrected item erased its current version only, so the version it replaced kept
its value and "What my agent remembers" still showed it under History (seen in
production on 2026-11-26). This erases every earlier version of an item already
forgotten and erased. Items forgotten under a disclosed retention rule are left
as they are. It cannot be undone.

Revision ID: c4e8b2f71a90
Revises: a9d3e61c27f5
Create Date: 2026-11-26
"""
from collections.abc import Sequence

from alembic import op

revision: str = 'c4e8b2f71a90'
down_revision: str | Sequence[str] | None = 'a9d3e61c27f5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE TEMPORARY TABLE forgotten_versions ON COMMIT DROP AS "
        "WITH RECURSIVE chain(id) AS ("
        " SELECT supersedes_id FROM agent_memory_items"
        " WHERE state = 'deleted' AND retention_state = 'erased' AND supersedes_id IS NOT NULL"
        " UNION"
        " SELECT m.supersedes_id FROM agent_memory_items m JOIN chain c ON m.id = c.id"
        " WHERE m.supersedes_id IS NOT NULL"
        ") SELECT id FROM chain"
    )
    op.execute("DELETE FROM memory_embeddings WHERE item_id IN (SELECT id FROM forgotten_versions)")
    op.execute(
        "UPDATE agent_memory_items SET state = 'deleted', retention_state = 'erased', "
        "value = NULL, payload = NULL, source_quote = NULL "
        "WHERE id IN (SELECT id FROM forgotten_versions)"
    )


def downgrade() -> None:
    # Erased values cannot be restored.
    pass
