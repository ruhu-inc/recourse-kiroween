"""professional profile pause and operator suspension state

Revision ID: c3e7a9f120b4
Revises: f2a9c4b8e107
Create Date: 2026-11-19 02:14:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3e7a9f120b4"
down_revision: str | Sequence[str] | None = "f2a9c4b8e107"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "lawyer_profiles",
        sa.Column("state_before_suspension", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("paused_by_user_id", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("resumed_by_user_id", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("resumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("suspended_by_subject", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("suspension_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("suspension_lifted_by_subject", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("suspension_lifted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "lawyer_profiles",
        sa.Column("suspension_lift_reason", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "fk_lawyer_profiles_paused_by",
        "lawyer_profiles",
        "users",
        ["paused_by_user_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_lawyer_profiles_resumed_by",
        "lawyer_profiles",
        "users",
        ["resumed_by_user_id"],
        ["id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_lawyer_profiles_resumed_by", "lawyer_profiles", type_="foreignkey")
    op.drop_constraint("fk_lawyer_profiles_paused_by", "lawyer_profiles", type_="foreignkey")
    op.drop_column("lawyer_profiles", "suspension_lift_reason")
    op.drop_column("lawyer_profiles", "suspension_lifted_at")
    op.drop_column("lawyer_profiles", "suspension_lifted_by_subject")
    op.drop_column("lawyer_profiles", "suspension_reason")
    op.drop_column("lawyer_profiles", "suspended_at")
    op.drop_column("lawyer_profiles", "suspended_by_subject")
    op.drop_column("lawyer_profiles", "resumed_at")
    op.drop_column("lawyer_profiles", "resumed_by_user_id")
    op.drop_column("lawyer_profiles", "paused_at")
    op.drop_column("lawyer_profiles", "paused_by_user_id")
    op.drop_column("lawyer_profiles", "state_before_suspension")
