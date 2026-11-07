"""task tree and lifetime

Revision ID: c9a82730fb51
Revises: b5c73d09ea24
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9a82730fb51"
down_revision: str | Sequence[str] | None = "b5c73d09ea24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("durable_tasks", sa.Column("parent_task_id", sa.String(32), nullable=True))
    op.add_column("durable_tasks", sa.Column("mandate_id", sa.String(32), nullable=True))
    op.add_column("durable_tasks", sa.Column("recipient_agent_id", sa.String(32), nullable=True))
    op.add_column("durable_tasks", sa.Column("paused_by_task_id", sa.String(32), nullable=True))
    op.add_column("durable_tasks", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    for column, target in (
        ("parent_task_id", "durable_tasks"), ("mandate_id", "agent_mandates"),
        ("recipient_agent_id", "agent_identities"), ("paused_by_task_id", "durable_tasks"),
    ):
        op.create_foreign_key(f"fk_task_{column}", "durable_tasks", target, [column], ["id"])
    op.create_index("ix_durable_tasks_parent_task_id", "durable_tasks", ["parent_task_id"])
    op.create_index("uq_root_task_mandate", "durable_tasks", ["mandate_id"], unique=True,
                    postgresql_where=sa.text("parent_task_id IS NULL AND mandate_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_root_task_mandate", table_name="durable_tasks")
    op.drop_index("ix_durable_tasks_parent_task_id", table_name="durable_tasks")
    for column in ("paused_by_task_id", "recipient_agent_id", "mandate_id", "parent_task_id"):
        op.drop_constraint(f"fk_task_{column}", "durable_tasks", type_="foreignkey")
        op.drop_column("durable_tasks", column)
    op.drop_column("durable_tasks", "expires_at")
