"""durable personal conversation requests

Revision ID: 2e781db934a6
Revises: 1c8f62a9d504
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2e781db934a6"
down_revision: str | Sequence[str] | None = "1c8f62a9d504"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "conversation_requests",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("inquiry_id", sa.String(32), sa.ForeignKey("inquiries.id"), nullable=False),
        sa.Column("owner_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False),
        sa.Column("user_turn_id", sa.String(32), sa.ForeignKey("conversation_turns.id"), nullable=False),
        sa.Column("client_request_id", sa.String(128), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("context_hash", sa.String(64), nullable=False),
        sa.Column("max_tokens", sa.BigInteger(), nullable=False),
        sa.Column("max_cost_usd_nanos", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("inquiry_id", "client_request_id", name="uq_conversation_client_request"),
        sa.UniqueConstraint("task_id", name="uq_conversation_task"),
        sa.UniqueConstraint("user_turn_id", name="uq_conversation_user_turn"),
    )
    op.create_index("ix_conversation_requests_inquiry_id", "conversation_requests", ["inquiry_id"])
    op.add_column("processing_jobs", sa.Column("conversation_request_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_job_conversation", "processing_jobs", "conversation_requests",
                          ["conversation_request_id"], ["id"])
    op.create_unique_constraint("uq_job_conversation", "processing_jobs", ["conversation_request_id"])
    op.alter_column("processing_jobs", "message_id", existing_type=sa.String(32), nullable=True)
    op.create_check_constraint("ck_job_origin", "processing_jobs",
        "(kind = 'inbound_request' AND message_id IS NOT NULL AND conversation_request_id IS NULL) "
        "OR (kind = 'personal_conversation' AND message_id IS NULL AND conversation_request_id IS NOT NULL)")


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM conversation_requests LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve durable conversation requests")
    op.drop_constraint("ck_job_origin", "processing_jobs", type_="check")
    op.alter_column("processing_jobs", "message_id", existing_type=sa.String(32), nullable=False)
    op.drop_constraint("uq_job_conversation", "processing_jobs", type_="unique")
    op.drop_constraint("fk_job_conversation", "processing_jobs", type_="foreignkey")
    op.drop_column("processing_jobs", "conversation_request_id")
    op.drop_index("ix_conversation_requests_inquiry_id", table_name="conversation_requests")
    op.drop_table("conversation_requests")
