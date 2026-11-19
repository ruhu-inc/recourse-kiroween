"""screening clearance scope, read audit, and consultation workflow tables

Revision ID: d4f1a8c3b209
Revises: f2a9c4b8e107
Create Date: 2026-11-19 02:55:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d4f1a8c3b209"
down_revision: str | Sequence[str] | None = "f2a9c4b8e107"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add clearance scope columns, screening_reads audit table, and consultation tables."""
    op.add_column(
        "conflict_screenings",
        sa.Column("permitted_purpose", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "conflict_screenings",
        sa.Column("permitted_roles", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "conflict_screenings",
        sa.Column(
            "permitted_field_classes", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column(
        "conflict_screenings",
        sa.Column("files_allowed", sa.Boolean(), nullable=True),
    )

    op.create_table(
        "screening_reads",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("screening_id", sa.String(length=32), nullable=False),
        sa.Column("reader_user_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("screening_revision", sa.Integer(), nullable=False),
        sa.Column(
            "read_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["reader_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["screening_id"], ["conflict_screenings.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_screening_reads_screening_id", "screening_reads", ["screening_id"])
    op.create_index("ix_screening_reads_reader_user_id", "screening_reads", ["reader_user_id"])
    op.create_index(
        "ix_screening_reads_screening_at", "screening_reads", ["screening_id", "read_at"]
    )

    op.create_table(
        "consultation_packages",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("client_request_id", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=128), nullable=False),
        sa.Column(
            "fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("brief", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("state_reason", sa.String(length=64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("screening_id", sa.String(length=32), nullable=True),
        sa.Column("screening_revision", sa.Integer(), nullable=True),
        sa.Column("consent_id", sa.String(length=32), nullable=True),
        sa.Column("consent_revision", sa.Integer(), nullable=True),
        sa.Column("outbox_event_id", sa.String(length=32), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("decision_reason_code", sa.String(length=48), nullable=True),
        sa.CheckConstraint(
            "state IN ('draft','approved','delivered','accepted_request','declined_request',"
            "'info_requested','withdrawn','invalidated','expired')",
            name="ck_consultation_package_state",
        ),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["consent_id"], ["substantive_consents.id"]),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["outbox_event_id"], ["outbox_events.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["screening_id"], ["conflict_screenings.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_user_id", "client_request_id", name="uq_consultation_pkg_request"),
    )
    op.create_index("ix_consultation_packages_owner_user_id", "consultation_packages", ["owner_user_id"])
    op.create_index("ix_consultation_packages_matter_id", "consultation_packages", ["matter_id"])
    op.create_index(
        "ix_consultation_pkg_matter_recipient",
        "consultation_packages",
        ["matter_id", "recipient_agent_id"],
    )

    op.create_table(
        "consultation_inbox_items",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("package_id", sa.String(length=32), nullable=False),
        sa.Column("recipient_agent_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("package_revision", sa.Integer(), nullable=False),
        sa.Column("approved_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivery_receipt_hash", sa.String(length=64), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("decision_reason_code", sa.String(length=48), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending','accepted_request','declined_request','info_requested',"
            "'invalidated')",
            name="ck_consultation_inbox_state",
        ),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["package_id"], ["consultation_packages.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_id"], ["agent_identities.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("package_id", name="uq_consultation_inbox_package"),
    )
    op.create_index(
        "ix_consultation_inbox_items_recipient_agent_id",
        "consultation_inbox_items",
        ["recipient_agent_id"],
    )
    op.create_index(
        "ix_consultation_inbox_recipient_state",
        "consultation_inbox_items",
        ["recipient_agent_id", "state"],
    )

    op.create_table(
        "consultation_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("package_id", sa.String(length=32), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("from_state", sa.String(length=24), nullable=False),
        sa.Column("to_state", sa.String(length=24), nullable=False),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.Column("actor_kind", sa.String(length=16), nullable=False),
        sa.Column("reason_code", sa.String(length=48), nullable=True),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.Column("intent_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["package_id"], ["consultation_packages.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("package_id", "operation_id", name="uq_consultation_operation"),
    )
    op.create_index("ix_consultation_events_package_id", "consultation_events", ["package_id"])

    # Task 4.5: extend in_app_notifications.object_type check constraint for consultations.
    op.drop_constraint(
        "ck_in_app_notifications_object_type", "in_app_notifications", type_="check"
    )
    op.create_check_constraint(
        "ck_in_app_notifications_object_type",
        "in_app_notifications",
        "object_type IN ('matter','task','screening','disclosure_request',"
        "'review','thread','consultation')",
    )


def downgrade() -> None:
    """Drop consultation tables, screening_reads, and clearance scope columns."""
    op.drop_constraint(
        "ck_in_app_notifications_object_type", "in_app_notifications", type_="check"
    )
    op.create_check_constraint(
        "ck_in_app_notifications_object_type",
        "in_app_notifications",
        "object_type IN ('matter','task','screening','disclosure_request','review','thread')",
    )
    op.drop_index("ix_consultation_events_package_id", table_name="consultation_events")
    op.drop_table("consultation_events")
    op.drop_index("ix_consultation_inbox_recipient_state", table_name="consultation_inbox_items")
    op.drop_index(
        "ix_consultation_inbox_items_recipient_agent_id", table_name="consultation_inbox_items"
    )
    op.drop_table("consultation_inbox_items")
    op.drop_index("ix_consultation_pkg_matter_recipient", table_name="consultation_packages")
    op.drop_index("ix_consultation_packages_matter_id", table_name="consultation_packages")
    op.drop_index("ix_consultation_packages_owner_user_id", table_name="consultation_packages")
    op.drop_table("consultation_packages")
    op.drop_index("ix_screening_reads_screening_at", table_name="screening_reads")
    op.drop_index("ix_screening_reads_reader_user_id", table_name="screening_reads")
    op.drop_index("ix_screening_reads_screening_id", table_name="screening_reads")
    op.drop_table("screening_reads")
    op.drop_column("conflict_screenings", "files_allowed")
    op.drop_column("conflict_screenings", "permitted_field_classes")
    op.drop_column("conflict_screenings", "permitted_roles")
    op.drop_column("conflict_screenings", "permitted_purpose")
