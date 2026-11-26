"""Erase the memory items of matters deleted before deletion reached them.

Requirement 25.6: deleting a matter deletes its matter-class memory items. Before
this change, matter deletion marked the facts deleted but left their
memory items and embeddings, so "What my agent remembers" still listed them
(seen in production on 2026-11-26). This applies the same erasure to matters
already deleted. It cannot be undone: the values are erased, as deletion intends.

Revision ID: a9d3e61c27f5
Revises: f2c7a9e4b318
Create Date: 2026-11-26
"""
from collections.abc import Sequence

from alembic import op

revision: str = 'a9d3e61c27f5'
down_revision: str | Sequence[str] | None = 'f2c7a9e4b318'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM memory_embeddings WHERE item_id IN ("
        "SELECT m.id FROM agent_memory_items m JOIN inquiries i ON i.id = m.inquiry_id "
        "WHERE i.deletion_generation > 0)"
    )
    op.execute(
        "UPDATE agent_memory_items SET state = 'deleted', retention_state = 'erased', "
        "value = NULL, payload = NULL, source_quote = NULL, revision = revision + 1 "
        "WHERE state <> 'deleted' AND inquiry_id IN ("
        "SELECT id FROM inquiries WHERE deletion_generation > 0)"
    )


def downgrade() -> None:
    # Erased values cannot be restored.
    pass
