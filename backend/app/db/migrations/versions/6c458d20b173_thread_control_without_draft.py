"""Allow explicit conversation control before a generated response needs review.

Revision ID: 6c458d20b173
Revises: 5b347c19a062
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6c458d20b173"
down_revision: str | Sequence[str] | None = "5b347c19a062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Preserve existing review links, intents and receipts exactly as recorded.
    for table in ("professional_thread_controls", "thread_control_operations"):
        op.alter_column(table, "review_id", existing_type=sa.String(32), nullable=True)


def downgrade() -> None:
    for table in ("professional_thread_controls", "thread_control_operations"):
        if op.get_bind().execute(sa.text(
            f"SELECT 1 FROM {table} WHERE review_id IS NULL LIMIT 1",  # noqa: S608 - fixed names
        )).first():
            raise RuntimeError("downgrade cannot preserve conversation control without a review")
    for table in ("professional_thread_controls", "thread_control_operations"):
        op.alter_column(table, "review_id", existing_type=sa.String(32), nullable=False)
