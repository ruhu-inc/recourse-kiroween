"""step authority and progress projections

Revision ID: 3f9ac5d82710
Revises: 2e781db934a6
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3f9ac5d82710"
down_revision: str | Sequence[str] | None = "2e781db934a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing jobs/steps have no proven task-lease binding or output snapshot.
    # Leave those unknown rather than generating approval/projection evidence.
    op.add_column("processing_jobs", sa.Column("task_fencing_token", sa.Integer(), nullable=True))
    op.add_column("processing_jobs", sa.Column("task_state_revision", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_job_task_binding", "processing_jobs",
        "(task_fencing_token IS NULL AND task_state_revision IS NULL) OR "
        "(task_fencing_token IS NOT NULL AND task_fencing_token > 0 "
        "AND task_state_revision IS NOT NULL AND task_state_revision >= 0)")
    for column in (
        sa.Column("job_id", sa.String(32), nullable=True),
        sa.Column("state_revision", sa.Integer(), nullable=True),
        sa.Column("output_snapshot", sa.Text(), nullable=True),
        sa.Column("snapshot_hash", sa.String(64), nullable=True),
        sa.Column("authority_hash", sa.String(64), nullable=True),
        sa.Column("projection_state", sa.String(32), nullable=True),
    ):
        op.add_column("application_step_commits", column)
    op.create_foreign_key("fk_step_job", "application_step_commits", "processing_jobs",
                          ["job_id"], ["id"])
    op.create_index("ix_application_step_commits_job_id", "application_step_commits", ["job_id"])
    op.create_index("ix_application_step_commits_projection_state", "application_step_commits",
                    ["projection_state"])
    op.create_table(
        "authority_decisions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("step_commit_id", sa.String(32), sa.ForeignKey("application_step_commits.id"), nullable=False),
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), nullable=False),
        sa.Column("actor_agent_id", sa.String(32), sa.ForeignKey("agent_identities.id"), nullable=False),
        sa.Column("owner_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action_type", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("reason_codes", sa.Text(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("step_commit_id", name="uq_authority_step"),
    )
    op.create_table(
        "task_projections",
        sa.Column("task_id", sa.String(32), sa.ForeignKey("durable_tasks.id"), primary_key=True),
        sa.Column("step_commit_id", sa.String(32), sa.ForeignKey("application_step_commits.id"), nullable=False),
        sa.Column("state_revision", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM authority_decisions LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve recorded step authority")
    if op.get_bind().execute(sa.text("SELECT 1 FROM application_step_commits WHERE output_snapshot IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve committed result snapshots")
    if op.get_bind().execute(sa.text("SELECT 1 FROM processing_jobs WHERE task_fencing_token IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve worker task-lease bindings")
    if op.get_bind().execute(sa.text("SELECT 1 FROM task_projections LIMIT 1")).first():
        raise RuntimeError("downgrade cannot preserve progress projections")
    op.drop_table("task_projections")
    op.drop_table("authority_decisions")
    op.drop_index("ix_application_step_commits_projection_state", table_name="application_step_commits")
    op.drop_index("ix_application_step_commits_job_id", table_name="application_step_commits")
    op.drop_constraint("fk_step_job", "application_step_commits", type_="foreignkey")
    for name in ("projection_state", "authority_hash", "snapshot_hash", "output_snapshot", "state_revision", "job_id"):
        op.drop_column("application_step_commits", name)
    op.drop_constraint("ck_job_task_binding", "processing_jobs", type_="check")
    op.drop_column("processing_jobs", "task_state_revision")
    op.drop_column("processing_jobs", "task_fencing_token")
