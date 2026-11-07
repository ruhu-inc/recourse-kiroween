"""Advanced delegation ceilings, action-free simulation and scheduled follow-ups.

Revision ID: 4cd062e9317a
Revises: 3ab918c0472f
"""
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "4cd062e9317a"
down_revision = "3ab918c0472f"
branch_labels = None
depends_on = None


def common() -> list[sa.Column[Any]]:
    return [sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table("agent_simulation_runs", *common(),
        sa.Column("config_id", sa.String(32), sa.ForeignKey("agent_configurations.id"), nullable=False),
        sa.Column("draft_id", sa.String(32), sa.ForeignKey("agent_builder_drafts.id"), nullable=False),
        sa.Column("binding_hash", sa.String(64), nullable=False), sa.Column("bindings", sa.Text(), nullable=False),
        sa.Column("results", sa.Text(), nullable=False), sa.Column("state", sa.String(32), nullable=False))
    op.create_table("delegation_executions", *common(),
        sa.Column("thread_id", sa.String(32), sa.ForeignKey("network_threads.id"), nullable=False),
        sa.Column("root_task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False),
        sa.Column("agent_id", sa.String(32), sa.ForeignKey("agent_identities.id"), nullable=False),
        sa.Column("config_id", sa.String(32), sa.ForeignKey("agent_configurations.id"), nullable=False),
        sa.Column("policy_id", sa.String(32), sa.ForeignKey("delegation_policy_versions.id"), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False), sa.Column("state", sa.String(32), nullable=False),
        sa.Column("cursor", sa.String(128), nullable=False), sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("thread_id", "root_task_id", name="uq_delegation_execution"))
    op.create_table("delegation_guards",
        sa.Column("agent_id", sa.String(32), sa.ForeignKey("agent_identities.id"), primary_key=True),
        sa.Column("period", sa.Date(), primary_key=True))
    op.create_table("delegation_followups", *common(),
        sa.Column("execution_id", sa.String(32), sa.ForeignKey("delegation_executions.id"), nullable=False),
        sa.Column("origin_message_id", sa.String(32), sa.ForeignKey("agent_messages.id"), nullable=False),
        sa.Column("kind", sa.String(32), server_default="reminder", nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False), sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("result_message_id", sa.String(32), sa.ForeignKey("agent_messages.id"), nullable=True),
        sa.Column("stop_reason", sa.String(255), nullable=True),
        sa.UniqueConstraint("execution_id", "origin_message_id", "ordinal", name="uq_delegation_followup"))


    op.add_column("processing_jobs", sa.Column("delegation_followup_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_job_followup", "processing_jobs", "delegation_followups", ["delegation_followup_id"], ["id"])
    op.create_unique_constraint("uq_job_delegation_followup", "processing_jobs", ["delegation_followup_id"])
    op.drop_constraint("ck_job_origin", "processing_jobs", type_="check")
    op.create_check_constraint("ck_job_origin", "processing_jobs",
        "(kind='inbound_request' AND message_id IS NOT NULL AND conversation_request_id IS NULL AND builder_generation_id IS NULL AND delegation_followup_id IS NULL) OR "
        "(kind='personal_conversation' AND message_id IS NULL AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL AND delegation_followup_id IS NULL) OR "
        "(kind='professional_builder' AND message_id IS NULL AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL AND delegation_followup_id IS NULL) OR "
        "(kind='delegation_followup' AND message_id IS NULL AND conversation_request_id IS NULL AND builder_generation_id IS NULL AND delegation_followup_id IS NOT NULL)")


def downgrade() -> None:
    for table in ("delegation_followups", "delegation_executions", "agent_simulation_runs"):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError("downgrade would discard delegation authority evidence")
    op.drop_constraint("ck_job_origin", "processing_jobs", type_="check")
    op.drop_constraint("uq_job_delegation_followup", "processing_jobs", type_="unique")
    op.drop_constraint("fk_job_followup", "processing_jobs", type_="foreignkey")
    op.drop_column("processing_jobs", "delegation_followup_id")
    op.create_check_constraint("ck_job_origin", "processing_jobs",
        "(kind='inbound_request' AND message_id IS NOT NULL AND conversation_request_id IS NULL AND builder_generation_id IS NULL) OR "
        "(kind='personal_conversation' AND message_id IS NULL AND conversation_request_id IS NOT NULL AND builder_generation_id IS NULL) OR "
        "(kind='professional_builder' AND message_id IS NULL AND conversation_request_id IS NULL AND builder_generation_id IS NOT NULL)")
    op.drop_table("delegation_followups")
    op.drop_table("delegation_guards")
    op.drop_table("delegation_executions")
    op.drop_table("agent_simulation_runs")
