"""in-app notifications

Revision ID: 9c4e7b1a2d3f
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 00:45:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9c4e7b1a2d3f"
down_revision: str | Sequence[str] | None = "d51ef4ffbdd5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the durable in_app_notifications table."""
    op.create_table(
        "in_app_notifications",
        sa.Column("principal_id", sa.String(length=32), nullable=False),
        sa.Column("notification_type", sa.String(length=48), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("object_id", sa.String(length=32), nullable=False),
        sa.Column("status_code", sa.String(length=48), nullable=False),
        sa.Column("dedup_key", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "notification_type IN ('screening_requested','screening_updated',"
            "'exact_consent_requested','request_held','review_needed','consultation_update')",
            name="ck_in_app_notifications_type",
        ),
        sa.CheckConstraint(
            "object_type IN ('matter','task','screening','disclosure_request','review','thread')",
            name="ck_in_app_notifications_object_type",
        ),
        sa.ForeignKeyConstraint(["principal_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedup_key", name="uq_in_app_notifications_dedup_key"),
    )
    op.create_index(
        op.f("ix_in_app_notifications_principal_id"),
        "in_app_notifications",
        ["principal_id"],
        unique=False,
    )
    op.create_index(
        "ix_in_app_notifications_principal_created",
        "in_app_notifications",
        ["principal_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_in_app_notifications_object",
        "in_app_notifications",
        ["object_type", "object_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop the in_app_notifications table."""
    op.drop_index("ix_in_app_notifications_object", table_name="in_app_notifications")
    op.drop_index("ix_in_app_notifications_principal_created", table_name="in_app_notifications")
    op.drop_index(op.f("ix_in_app_notifications_principal_id"), table_name="in_app_notifications")
    op.drop_table("in_app_notifications")
