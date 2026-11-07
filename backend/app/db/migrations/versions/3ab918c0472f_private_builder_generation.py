"""Budgeted private workflow generation and confirmed requirements.

Revision ID: 3ab918c0472f
Revises: 12ad48cb703e
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "3ab918c0472f"
down_revision = "12ad48cb703e"
branch_labels = None
depends_on = None


def common() -> list[sa.Column[Any]]:
    return [sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.add_column("agent_builder_drafts", sa.Column("advanced", sa.Text(), server_default="{}", nullable=False))
    op.create_table("builder_generations", *common(),
        sa.Column("draft_id", sa.String(32), sa.ForeignKey("agent_builder_drafts.id"), nullable=False),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False, unique=True),
        sa.Column("operation_id", sa.String(128), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("narrative", sa.Text(), nullable=False),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("context_hash", sa.String(64), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("max_tokens", sa.Integer(), nullable=False),
        sa.Column("max_model_calls", sa.Integer(), nullable=False),
        sa.Column("max_cost_usd_nanos", sa.Integer(), nullable=False),
        sa.UniqueConstraint("draft_id", "operation_id", name="uq_builder_generation_op"))
    op.create_table("builder_requirements", *common(),
        sa.Column("draft_id", sa.String(32), sa.ForeignKey("agent_builder_drafts.id"), nullable=False),
        sa.Column("generation_id", sa.String(32), sa.ForeignKey("builder_generations.id"), nullable=False),
        sa.Column("meaning", sa.Text(), nullable=False), sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False), sa.Column("disposition", sa.String(32), nullable=False),
        sa.Column("confirmed_by_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("confirmed_revision", sa.Integer(), nullable=True),
        sa.Column("withdrawn_by_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("withdrawn_revision", sa.Integer(), nullable=True))
    op.add_column("processing_jobs", sa.Column("builder_generation_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_job_builder", "processing_jobs", "builder_generations", ["builder_generation_id"], ["id"])
    op.create_unique_constraint("uq_job_builder", "processing_jobs", ["builder_generation_id"])
    op.drop_constraint("ck_job_origin", "processing_jobs", type_="check")
    op.create_check_constraint("ck_job_origin", "processing_jobs",
        "(kind='inbound_request' AND message_id IS NOT NULL AND conversation_request_id IS NULL AND builder_generation_id IS NULL) OR "
        "(kind='personal_conversation' AND message_id IS NULL AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL) OR "
        "(kind='professional_builder' AND message_id IS NULL AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL)")


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM builder_generations LIMIT 1")).first():
        raise RuntimeError("downgrade would discard private builder usage evidence")
    op.drop_constraint("ck_job_origin", "processing_jobs", type_="check")
    op.drop_constraint("uq_job_builder", "processing_jobs", type_="unique")
    op.drop_constraint("fk_job_builder", "processing_jobs", type_="foreignkey")
    op.drop_column("processing_jobs", "builder_generation_id")
    op.create_check_constraint("ck_job_origin", "processing_jobs",
        "(kind='inbound_request' AND message_id IS NOT NULL AND conversation_request_id IS NULL) OR "
        "(kind='personal_conversation' AND message_id IS NULL AND conversation_request_id IS NOT NULL)")
    op.drop_table("builder_requirements")
    op.drop_table("builder_generations")
    op.drop_column("agent_builder_drafts", "advanced")
