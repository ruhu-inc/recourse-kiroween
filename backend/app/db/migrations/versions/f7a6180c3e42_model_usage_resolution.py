"""model usage resolution

Revision ID: f7a6180c3e42
Revises: e4f9b3c8a207
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7a6180c3e42"
down_revision: str | Sequence[str] | None = "e4f9b3c8a207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_calls", sa.Column("accounted_tokens", sa.BigInteger(), nullable=True))
    op.execute("UPDATE model_calls SET accounted_tokens = actual_input_tokens + "
               "actual_output_tokens WHERE state IN ('settled', 'exceeded') "
               "AND actual_input_tokens IS NOT NULL AND actual_output_tokens IS NOT NULL")
    op.create_table(
        "model_usage_resolutions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), nullable=False),
        sa.Column("resolved_by_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("receipt_snapshot_hash", sa.String(64), nullable=False),
        sa.Column("evidence_reference", sa.String(256), nullable=False),
        sa.Column("evidence_sha256", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("reported_input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("reported_output_tokens", sa.BigInteger(), nullable=True),
        sa.Column("tokens_accounted", sa.BigInteger(), nullable=False),
        sa.Column("cost_accounted_usd_nanos", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("call_id", name="uq_model_usage_resolution_call"),
    )
    op.create_table(
        "model_usage_observations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), nullable=False),
        sa.Column("observation_hash", sa.String(64), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("output_tokens", sa.BigInteger(), nullable=True),
        sa.Column("usage_source", sa.String(64), nullable=True),
        sa.Column("tokens_added", sa.BigInteger(), nullable=False),
        sa.Column("cost_added_usd_nanos", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("call_id", "observation_hash", name="uq_model_usage_observation"),
    )


def downgrade() -> None:
    op.drop_table("model_usage_observations")
    op.drop_table("model_usage_resolutions")
    op.drop_column("model_calls", "accounted_tokens")
