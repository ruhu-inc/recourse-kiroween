"""Explicit resource waits; never infer stops or owner resume authority.

Revision ID: 06efc72a51bd
Revises: f5deb61940ac
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "06efc72a51bd"
down_revision: str | Sequence[str] | None = "f5deb61940ac"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_budget_waits",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False),
        sa.Column("resource", sa.String(32), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_task_budget_waits_task_id", "task_budget_waits", ["task_id"])
    op.add_column("durable_tasks", sa.Column("budget_wait_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_task_budget_wait", "durable_tasks", "task_budget_waits", ["budget_wait_id"], ["id"])
    op.create_table(
        "task_budget_resumes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("wait_id", sa.String(32), sa.ForeignKey("task_budget_waits.id"), nullable=False, unique=True),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    connection = op.get_bind()
    if (connection.execute(sa.text("SELECT 1 FROM task_budget_waits LIMIT 1")).first()
            or connection.execute(sa.text("SELECT 1 FROM task_budget_resumes LIMIT 1")).first()
            or connection.execute(sa.text("SELECT 1 FROM durable_tasks WHERE budget_wait_id IS NOT NULL LIMIT 1")).first()):
        raise RuntimeError("downgrade cannot preserve task budget wait evidence")
    op.drop_table("task_budget_resumes")
    op.drop_constraint("fk_task_budget_wait", "durable_tasks", type_="foreignkey")
    op.drop_column("durable_tasks", "budget_wait_id")
    op.drop_index("ix_task_budget_waits_task_id", table_name="task_budget_waits")
    op.drop_table("task_budget_waits")
