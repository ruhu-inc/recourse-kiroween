"""task lease and step identity

Revision ID: 1c8f62a9d504
Revises: 0a4e95d6c821
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1c8f62a9d504"
down_revision: str | Sequence[str] | None = "0a4e95d6c821"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Legacy fencing tokens do not prove a current timed lease or a complete
    # step/action intent. Keep unknown values explicit rather than guessing.
    op.add_column("durable_tasks", sa.Column(
        "lease_expires_at", sa.DateTime(timezone=True), nullable=True,
    ))
    op.add_column("application_step_commits", sa.Column("request_hash", sa.String(64), nullable=True))
    op.drop_constraint("uq_step_id", "application_step_commits", type_="unique")
    op.create_unique_constraint("uq_task_step_id", "application_step_commits", ["task_id", "step_id"])
    op.add_column("outbox_events", sa.Column("step_commit_id", sa.String(32), nullable=True))
    op.create_foreign_key("fk_outbox_step_commit", "outbox_events", "application_step_commits",
                          ["step_commit_id"], ["id"])


def downgrade() -> None:
    # The old schema cannot represent equal local step IDs on different tasks.
    # Refuse that downgrade instead of dropping or rewriting committed history.
    connection = op.get_bind()
    duplicate = connection.execute(sa.text(
        "SELECT step_id FROM application_step_commits GROUP BY step_id HAVING count(*) > 1 LIMIT 1",
    )).first()
    if duplicate is not None:
        raise RuntimeError("downgrade cannot preserve task-scoped step identities")
    op.drop_constraint("fk_outbox_step_commit", "outbox_events", type_="foreignkey")
    op.drop_column("outbox_events", "step_commit_id")
    op.drop_constraint("uq_task_step_id", "application_step_commits", type_="unique")
    op.create_unique_constraint("uq_step_id", "application_step_commits", ["step_id"])
    op.drop_column("application_step_commits", "request_hash")
    op.drop_column("durable_tasks", "lease_expires_at")
