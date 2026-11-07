"""model usage budgets

Revision ID: d8e4a9062b17
Revises: c9a82730fb51
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8e4a9062b17"
down_revision: str | Sequence[str] | None = "c9a82730fb51"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    limits = (("max_tokens", "200000"), ("max_cost_usd_nanos", "1000000000"))
    for table in ("durable_tasks", "agent_mandates", "mandate_previews"):
        for name, default in limits:
            op.add_column(table, sa.Column(name, sa.BigInteger(), nullable=False,
                                          server_default=default))
            op.alter_column(table, name, server_default=None)
    for name in ("tokens_used", "tokens_reserved", "cost_accounted_usd_nanos",
                 "cost_reserved_usd_nanos"):
        op.add_column("durable_tasks", sa.Column(name, sa.BigInteger(), nullable=False,
                                                server_default="0"))
        op.alter_column("durable_tasks", name, server_default=None)
    op.create_table(
        "model_calls",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False),
        sa.Column("job_id", sa.String(32), sa.ForeignKey("processing_jobs.id"), nullable=False),
        sa.Column("lease_token", sa.Integer(), nullable=False),
        sa.Column("call_key", sa.String(64), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("model", sa.String(256), nullable=False),
        sa.Column("location", sa.String(64), nullable=False),
        sa.Column("count_source", sa.String(64), nullable=False),
        sa.Column("counted_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("max_output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("input_rate_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("output_rate_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("rate_source", sa.String(2048), nullable=False),
        sa.Column("rate_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reserved_tokens", sa.BigInteger(), nullable=False),
        sa.Column("reserved_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("actual_input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("actual_output_tokens", sa.BigInteger(), nullable=True),
        sa.Column("accounted_cost_usd_nanos", sa.BigInteger(), nullable=True),
        sa.Column("usage_source", sa.String(64), nullable=True),
        sa.Column("finish_reason", sa.String(32), nullable=True),
        sa.Column("result_text", sa.Text(), nullable=True),
        sa.Column("result_hash", sa.String(64), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.UniqueConstraint("job_id", "lease_token", "call_key", name="uq_model_call"),
    )
    op.create_index("ix_model_calls_task_id", "model_calls", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_model_calls_task_id", table_name="model_calls")
    op.drop_table("model_calls")
    for name in ("tokens_used", "tokens_reserved", "cost_accounted_usd_nanos",
                 "cost_reserved_usd_nanos"):
        op.drop_column("durable_tasks", name)
    for table in ("mandate_previews", "agent_mandates", "durable_tasks"):
        op.drop_column(table, "max_tokens")
        op.drop_column(table, "max_cost_usd_nanos")
