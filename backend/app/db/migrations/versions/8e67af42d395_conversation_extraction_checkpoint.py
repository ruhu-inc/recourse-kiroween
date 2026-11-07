"""Private extraction artifacts; existing responses acquire no invented checkpoints.

Revision ID: 8e67af42d395
Revises: 7d569e31c284
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8e67af42d395"
down_revision: str | Sequence[str] | None = "7d569e31c284"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversation_extractions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "request_id", sa.String(32), sa.ForeignKey("conversation_requests.id"), nullable=False
        ),
        sa.Column(
            "step_commit_id",
            sa.String(32),
            sa.ForeignKey("application_step_commits.id"),
            nullable=False,
        ),
        sa.Column("candidates", sa.Text(), nullable=False),
        sa.Column("candidates_hash", sa.String(64), nullable=False),
        sa.Column("next_call_sequence", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("request_id", name="uq_extraction_request"),
        sa.UniqueConstraint("step_commit_id", name="uq_extraction_step"),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM conversation_extractions LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve private extraction evidence")
    op.drop_table("conversation_extractions")
