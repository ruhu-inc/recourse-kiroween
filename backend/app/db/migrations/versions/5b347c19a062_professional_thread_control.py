"""professional conversation control and explicit human operations

Revision ID: 5b347c19a062
Revises: 4ac02f9d8316
"""
from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "5b347c19a062"
down_revision: str | Sequence[str] | None = "4ac02f9d8316"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def upgrade() -> None:
    # Existing threads gain no invented takeover or handoff approval records.
    op.create_table("professional_thread_controls",
        sa.Column("thread_id", sa.String(32), sa.ForeignKey("network_threads.id"), primary_key=True),
        sa.Column("review_id", sa.String(32), sa.ForeignKey("human_reviews.id"), nullable=False),
        sa.Column("controller_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("handoff_summary", sa.Text(), nullable=True),
        sa.Column("summary_hash", sa.String(64), nullable=True),
        sa.Column("handoff_exchange_hash", sa.String(64), nullable=True),
        *timestamps(),
        sa.CheckConstraint("mode IN ('human', 'agent') AND revision > 0", name="ck_thread_control"))
    op.create_table("thread_control_operations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("thread_id", sa.String(32), sa.ForeignKey("network_threads.id"), nullable=False),
        sa.Column("review_id", sa.String(32), sa.ForeignKey("human_reviews.id"), nullable=False),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False),
        sa.Column("originating_message_id", sa.String(32), sa.ForeignKey("agent_messages.id"), nullable=False),
        sa.Column("client_operation_id", sa.String(128), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("exchange_hash", sa.String(64), nullable=False),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("intent_hash", sa.String(64), nullable=False),
        sa.Column("result_message_id", sa.String(32), sa.ForeignKey("agent_messages.id"), nullable=True),
        sa.Column("step_commit_id", sa.String(32), sa.ForeignKey("application_step_commits.id"), nullable=True),
        *timestamps(),
        sa.UniqueConstraint("thread_id", "client_operation_id", name="uq_thread_control_operation"),
        sa.UniqueConstraint("task_id", name="uq_thread_control_task"),
        sa.UniqueConstraint("step_commit_id", name="uq_thread_control_step"),
        sa.CheckConstraint("action IN ('takeover', 'human_reply', 'resume') AND expected_revision >= 0",
                           name="ck_control_operation"))


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM thread_control_operations LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve human control operations")
    if op.get_bind().execute(sa.text("SELECT 1 FROM professional_thread_controls LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve conversation control state")
    op.drop_table("thread_control_operations")
    op.drop_table("professional_thread_controls")
