"""shared model allowances

Revision ID: e4f9b3c8a207
Revises: d8e4a9062b17
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4f9b3c8a207"
down_revision: str | Sequence[str] | None = "d8e4a9062b17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_calls", sa.Column(
        "allowance_status", sa.String(16), nullable=False, server_default="unassigned",
    ))
    op.alter_column("model_calls", "allowance_status", server_default=None)
    op.add_column("model_calls", sa.Column("allowance_scope_hash", sa.String(64), nullable=True))
    op.create_index("ix_model_calls_unassigned_usage", "model_calls", ["created_at"],
                    postgresql_where=sa.text("allowance_status <> 'bound'"))
    op.create_index("ix_model_calls_unassigned_open", "model_calls", ["state"],
                    postgresql_where=sa.text("allowance_status <> 'bound'"))
    op.create_table(
        "model_allowances",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("scope_key", sa.String(96), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("max_tokens", sa.BigInteger(), nullable=False),
        sa.Column("max_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("tokens_used", sa.BigInteger(), nullable=False),
        sa.Column("tokens_reserved", sa.BigInteger(), nullable=False),
        sa.Column("cost_accounted_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("cost_reserved_usd_nanos", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("scope_key", "period_start", name="uq_model_allowance"),
    )
    op.create_table(
        "model_call_allowances",
        sa.Column("call_id", sa.String(32), sa.ForeignKey("model_calls.id"), primary_key=True),
        sa.Column("allowance_id", sa.String(32), sa.ForeignKey("model_allowances.id"),
                  primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("model_call_allowances")
    op.drop_table("model_allowances")
    op.drop_index("ix_model_calls_unassigned_open", table_name="model_calls")
    op.drop_index("ix_model_calls_unassigned_usage", table_name="model_calls")
    op.drop_column("model_calls", "allowance_scope_hash")
    op.drop_column("model_calls", "allowance_status")
