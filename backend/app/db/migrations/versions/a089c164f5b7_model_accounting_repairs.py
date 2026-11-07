"""Exact operational repair receipts; never infer a historical scope.

Revision ID: a089c164f5b7
Revises: 9f78b053e4a6
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a089c164f5b7"
down_revision: str | Sequence[str] | None = "9f78b053e4a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_accounting_repairs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), nullable=False),
        sa.Column("client_operation_id", sa.String(128), nullable=False),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("evidence_reference", sa.String(256), nullable=False),
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("before_snapshot", sa.Text(), nullable=False),
        sa.Column("before_hash", sa.String(64), nullable=False),
        sa.Column("result_snapshot", sa.Text(), nullable=False),
        sa.Column("result_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("call_id", "client_operation_id", name="uq_model_accounting_repair"),
    )
    op.create_index("ix_model_accounting_repairs_call_id", "model_accounting_repairs", ["call_id"])


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM model_accounting_repairs LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve model accounting repair evidence")
    op.drop_table("model_accounting_repairs")
