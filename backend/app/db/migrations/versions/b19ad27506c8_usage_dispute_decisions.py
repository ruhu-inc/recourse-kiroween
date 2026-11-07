"""Append-only usage dispute follow-ups, without inferred decisions.

Revision ID: b19ad27506c8
Revises: a089c164f5b7
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b19ad27506c8"
down_revision: str | Sequence[str] | None = "a089c164f5b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_usage_dispute_decisions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), nullable=False),
        sa.Column(
            "resolution_id",
            sa.String(32),
            sa.ForeignKey("model_usage_resolutions.id"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("client_operation_id", sa.String(128), nullable=False),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("reported_input_tokens", sa.BigInteger()),
        sa.Column("reported_output_tokens", sa.BigInteger()),
        sa.Column("tokens_covered", sa.BigInteger(), nullable=False),
        sa.Column("cost_covered_usd_nanos", sa.BigInteger(), nullable=False),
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
        sa.UniqueConstraint("call_id", "client_operation_id", name="uq_usage_dispute_operation"),
        sa.UniqueConstraint("call_id", "revision", name="uq_usage_dispute_revision"),
    )
    op.create_index(
        "ix_model_usage_dispute_decisions_call_id", "model_usage_dispute_decisions", ["call_id"]
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM model_usage_dispute_decisions LIMIT 1"))
        .first()
    ):
        raise RuntimeError("downgrade cannot preserve usage dispute evidence")
    op.drop_table("model_usage_dispute_decisions")
