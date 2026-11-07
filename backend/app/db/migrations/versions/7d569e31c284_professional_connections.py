"""Professional relationships and exact human-command receipts.

Revision ID: 7d569e31c284
Revises: 6c458d20b173
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "7d569e31c284"
down_revision: str | Sequence[str] | None = "6c458d20b173"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def upgrade() -> None:
    op.create_table(
        "professional_connections",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "profile_a_id", sa.String(32), sa.ForeignKey("lawyer_profiles.id"), nullable=False
        ),
        sa.Column(
            "profile_b_id", sa.String(32), sa.ForeignKey("lawyer_profiles.id"), nullable=False
        ),
        sa.Column("requested_by_profile_id", sa.String(32), sa.ForeignKey("lawyer_profiles.id")),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("blocked_by_a", sa.Boolean(), nullable=False),
        sa.Column("blocked_by_b", sa.Boolean(), nullable=False),
        *timestamps(),
        sa.UniqueConstraint("profile_a_id", "profile_b_id", name="uq_connection_pair"),
        sa.CheckConstraint(
            "profile_a_id < profile_b_id AND revision > 0", name="ck_connection_pair"
        ),
        sa.CheckConstraint(
            "state IN ('pending','accepted','declined','blocked')", name="ck_connection_state"
        ),
        sa.CheckConstraint(
            "(state = 'blocked') = (blocked_by_a OR blocked_by_b)", name="ck_connection_block"
        ),
        sa.CheckConstraint(
            "(requested_by_profile_id IS NOT NULL AND "
            "requested_by_profile_id IN (profile_a_id, profile_b_id)) OR "
            "(requested_by_profile_id IS NULL AND state = 'blocked')",
            name="ck_connection_requester",
        ),
    )
    op.create_table(
        "connection_commands",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "connection_id",
            sa.String(32),
            sa.ForeignKey("professional_connections.id"),
            nullable=False,
        ),
        sa.Column(
            "actor_profile_id", sa.String(32), sa.ForeignKey("lawyer_profiles.id"), nullable=False
        ),
        sa.Column("actor_user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("client_operation_id", sa.String(128), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("intent_hash", sa.String(64), nullable=False),
        sa.Column("authority_snapshot", sa.Text(), nullable=False),
        sa.Column("authority_hash", sa.String(64), nullable=False),
        sa.Column("result_snapshot", sa.Text(), nullable=False),
        sa.Column("result_hash", sa.String(64), nullable=False),
        *timestamps(),
        sa.UniqueConstraint(
            "actor_profile_id", "client_operation_id", name="uq_connection_operation"
        ),
        sa.UniqueConstraint("connection_id", "expected_revision", name="uq_connection_revision"),
        sa.CheckConstraint(
            "action IN ('request','accept','decline','block') AND expected_revision >= 0",
            name="ck_connection_command",
        ),
    )
    op.create_index(
        "ix_connection_commands_connection_id", "connection_commands", ["connection_id"]
    )


def downgrade() -> None:
    for table in ("connection_commands", "professional_connections"):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():  # noqa: S608
            raise RuntimeError("downgrade cannot preserve professional connection evidence")
    op.drop_table("connection_commands")
    op.drop_table("professional_connections")
