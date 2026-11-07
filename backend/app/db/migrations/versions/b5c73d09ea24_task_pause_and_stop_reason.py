"""task pause and stop reason

Revision ID: b5c73d09ea24
Revises: a71d048b9d12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5c73d09ea24"
down_revision: str | Sequence[str] | None = "a71d048b9d12"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("durable_tasks", sa.Column("paused_from_state", sa.String(32), nullable=True))
    op.add_column("durable_tasks", sa.Column("stop_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("durable_tasks", "stop_reason")
    op.drop_column("durable_tasks", "paused_from_state")
