"""Model admission guards, without inferred historical execution authority.

Revision ID: d3bcf49728ea
Revises: c2abe38617d9
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3bcf49728ea"
down_revision: str | Sequence[str] | None = "c2abe38617d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_admissions",
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), primary_key=True),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM model_admissions LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve model admission evidence")
    op.drop_table("model_admissions")
