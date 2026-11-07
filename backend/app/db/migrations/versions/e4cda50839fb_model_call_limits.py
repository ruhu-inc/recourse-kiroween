"""Explicit call limits, preserving unknown historical grants and actual receipts.

Revision ID: e4cda50839fb
Revises: d3bcf49728ea
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4cda50839fb"
down_revision: str | Sequence[str] | None = "d3bcf49728ea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "durable_tasks", "agent_mandates", "mandate_previews", "conversation_requests",
    "model_allowances", "model_budget_policy_versions", "model_call_budget_policies",
)


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("max_model_calls", sa.Integer(), nullable=True))
    op.create_index("ix_model_call_allowances_allowance_id", "model_call_allowances", ["allowance_id"])


def downgrade() -> None:
    for table in TABLES:
        if op.get_bind().execute(sa.text(
            f"SELECT 1 FROM {table} WHERE max_model_calls IS NOT NULL LIMIT 1"  # noqa: S608
        )).first():
            raise RuntimeError("downgrade cannot preserve recorded model-call limits")
    op.drop_index("ix_model_call_allowances_allowance_id", table_name="model_call_allowances")
    for table in reversed(TABLES):
        op.drop_column(table, "max_model_calls")
