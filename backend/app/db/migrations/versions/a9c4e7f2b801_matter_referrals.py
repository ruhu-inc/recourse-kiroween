"""matter referrals and append-only referral event history

Revision ID: a9c4e7f2b801
Revises: d4f1a8c3b209
Create Date: 2026-11-21 04:50:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a9c4e7f2b801"
down_revision: str | Sequence[str] | None = "d4f1a8c3b209"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create matter_referrals and referral_events tables."""
    op.create_table(
        "matter_referrals",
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
        sa.Column("referring_profile_id", sa.String(length=32), nullable=False),
        sa.Column("receiving_profile_id", sa.String(length=32), nullable=False),
        sa.Column("connection_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("client_user_id", sa.String(length=32), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("approved_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("client_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("client_approved_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("decision_reason_code", sa.String(length=64), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.CheckConstraint(
            "referring_profile_id <> receiving_profile_id AND revision > 0",
            name="ck_matter_referral_profiles_rev",
        ),
        sa.CheckConstraint(
            "state IN ('draft','awaiting_client_approval','sent','accepted',"
            "'declined','withdrawn','expired')",
            name="ck_matter_referral_state",
        ),
        sa.CheckConstraint(
            "(state NOT IN ('sent','accepted')) OR (client_approved_at IS NOT NULL)",
            name="ck_matter_referral_client_gate",
        ),
        sa.ForeignKeyConstraint(["client_approved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["client_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["connection_id"], ["professional_connections.id"]),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["receiving_profile_id"], ["lawyer_profiles.id"]),
        sa.ForeignKeyConstraint(["referring_profile_id"], ["lawyer_profiles.id"]),
        sa.ForeignKeyConstraint(["withdrawn_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "referring_profile_id",
            "idempotency_key",
            name="uq_matter_referral_idempotency",
        ),
    )
    op.create_index(
        "ix_matter_referrals_referring_profile_id",
        "matter_referrals",
        ["referring_profile_id"],
    )
    op.create_index(
        "ix_matter_referrals_receiving_profile_id",
        "matter_referrals",
        ["receiving_profile_id"],
    )
    op.create_index(
        "ix_matter_referrals_connection_id",
        "matter_referrals",
        ["connection_id"],
    )
    op.create_index(
        "ix_matter_referrals_matter_id",
        "matter_referrals",
        ["matter_id"],
    )
    op.create_index(
        "ix_matter_referrals_client_user_id",
        "matter_referrals",
        ["client_user_id"],
    )
    op.create_index(
        "ix_matter_referrals_receiving_state",
        "matter_referrals",
        ["receiving_profile_id", "state"],
    )
    op.create_index(
        "ix_matter_referrals_referring_state",
        "matter_referrals",
        ["referring_profile_id", "state"],
    )
    op.create_index(
        "ix_matter_referrals_client_state",
        "matter_referrals",
        ["client_user_id", "state"],
    )

    op.create_table(
        "referral_events",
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
        sa.Column("referral_id", sa.String(length=32), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("from_state", sa.String(length=32), nullable=False),
        sa.Column("to_state", sa.String(length=32), nullable=False),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.Column("actor_kind", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.Column("intent_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "action IN ('create','submit','client_approve','client_decline',"
            "'accept','decline','withdraw','expire')",
            name="ck_referral_event_action",
        ),
        sa.CheckConstraint(
            "actor_kind IN ('referring_lawyer','client','receiving_lawyer','system')",
            name="ck_referral_event_actor_kind",
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["referral_id"], ["matter_referrals.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("referral_id", "operation_id", name="uq_referral_event_operation"),
    )
    op.create_index("ix_referral_events_referral_id", "referral_events", ["referral_id"])
    op.create_index(
        "ix_referral_events_referral_created",
        "referral_events",
        ["referral_id", "created_at", "id"],
    )


def downgrade() -> None:
    """Drop referral_events and matter_referrals tables."""
    op.drop_index("ix_referral_events_referral_created", table_name="referral_events")
    op.drop_index("ix_referral_events_referral_id", table_name="referral_events")
    op.drop_table("referral_events")
    op.drop_index("ix_matter_referrals_client_state", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_referring_state", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_receiving_state", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_client_user_id", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_matter_id", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_connection_id", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_receiving_profile_id", table_name="matter_referrals")
    op.drop_index("ix_matter_referrals_referring_profile_id", table_name="matter_referrals")
    op.drop_table("matter_referrals")
