"""matter export packages and atomic matter deletion

Revision ID: e7a4c2b910f3
Revises: d51ef4ffbdd5
Create Date: 2026-11-19 01:44:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e7a4c2b910f3"
down_revision: str | Sequence[str] | None = "9c4e7b1a2d3f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "inquiries",
        sa.Column("memory_epoch", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "inquiries",
        sa.Column("deletion_generation", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "inquiries",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "facts",
        sa.Column(
            "retention_state",
            sa.String(length=16),
            server_default="normal",
            nullable=False,
        ),
    )
    op.add_column(
        "facts",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "conversation_turns",
        sa.Column(
            "excluded_from_context",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
    )

    op.create_table(
        "matter_export_packages",
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("matter_revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("format_version", sa.String(length=32), nullable=False),
        sa.Column("exported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("package_hash", sa.String(length=64), nullable=True),
        sa.Column("package_reference", sa.String(length=255), nullable=True),
        sa.Column("package_payload", sa.Text(), nullable=True),
        sa.Column("stale_reason", sa.String(length=64), nullable=True),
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
        sa.CheckConstraint(
            "state IN ('preparing', 'ready', 'stale', 'failed')",
            name="ck_matter_export_state",
        ),
        sa.CheckConstraint("matter_revision > 0", name="ck_matter_export_revision"),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_matter_export_packages_matter_id"),
        "matter_export_packages",
        ["matter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_matter_export_packages_owner_user_id"),
        "matter_export_packages",
        ["owner_user_id"],
        unique=False,
    )

    op.create_table(
        "matter_deletion_requests",
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("deletion_generation", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "outstanding_retention_classes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "retained_windows",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "state IN ('pending', 'completed')",
            name="ck_matter_deletion_state",
        ),
        sa.CheckConstraint("deletion_generation > 0", name="ck_matter_deletion_gen"),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("matter_id", "deletion_generation", name="uq_matter_deletion_gen"),
    )
    op.create_index(
        op.f("ix_matter_deletion_requests_matter_id"),
        "matter_deletion_requests",
        ["matter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_matter_deletion_requests_owner_user_id"),
        "matter_deletion_requests",
        ["owner_user_id"],
        unique=False,
    )

    op.create_table(
        "matter_deletion_intents",
        sa.Column("deletion_request_id", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("deletion_generation", sa.Integer(), nullable=False),
        sa.Column("target", sa.String(length=48), nullable=False),
        sa.Column("retention_class", sa.String(length=48), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("receipt_reference", sa.String(length=255), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('pending', 'acknowledged', 'failed')",
            name="ck_matter_deletion_intent_status",
        ),
        sa.ForeignKeyConstraint(["deletion_request_id"], ["matter_deletion_requests.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_matter_deletion_intent_idem"),
    )
    op.create_index(
        op.f("ix_matter_deletion_intents_deletion_request_id"),
        "matter_deletion_intents",
        ["deletion_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_matter_deletion_intents_matter_id"),
        "matter_deletion_intents",
        ["matter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_matter_deletion_intents_owner_user_id"),
        "matter_deletion_intents",
        ["owner_user_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        op.f("ix_matter_deletion_intents_owner_user_id"),
        table_name="matter_deletion_intents",
    )
    op.drop_index(
        op.f("ix_matter_deletion_intents_matter_id"),
        table_name="matter_deletion_intents",
    )
    op.drop_index(
        op.f("ix_matter_deletion_intents_deletion_request_id"),
        table_name="matter_deletion_intents",
    )
    op.drop_table("matter_deletion_intents")

    op.drop_index(
        op.f("ix_matter_deletion_requests_owner_user_id"),
        table_name="matter_deletion_requests",
    )
    op.drop_index(
        op.f("ix_matter_deletion_requests_matter_id"),
        table_name="matter_deletion_requests",
    )
    op.drop_table("matter_deletion_requests")

    op.drop_index(
        op.f("ix_matter_export_packages_owner_user_id"),
        table_name="matter_export_packages",
    )
    op.drop_index(
        op.f("ix_matter_export_packages_matter_id"),
        table_name="matter_export_packages",
    )
    op.drop_table("matter_export_packages")

    op.drop_column("conversation_turns", "excluded_from_context")
    op.drop_column("facts", "deleted_at")
    op.drop_column("facts", "retention_state")
    op.drop_column("inquiries", "deleted_at")
    op.drop_column("inquiries", "deletion_generation")
    op.drop_column("inquiries", "memory_epoch")
