"""Lawyer-added legal sources, versions, and human verification receipts.

Implements legal-research Requirement 23 (Group 9, B21-B24).

Revision ID: c2e7b4a91f38
Revises: 8a4c6e1f2d90
Create Date: 2026-12-02
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c2e7b4a91f38"
down_revision: str | Sequence[str] | None = "8a4c6e1f2d90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lawyer_added_sources",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", sa.String(length=32), nullable=False),
        sa.Column("submitted_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("organisation_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("source_kind", sa.String(length=32), nullable=False),
        sa.Column("submitted_url", sa.String(length=1024), nullable=True),
        sa.Column("jurisdiction", sa.String(length=120), nullable=True),
        sa.Column("authority_kind", sa.String(length=120), nullable=True),
        sa.Column("scope_label", sa.String(length=255), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("client_request_id", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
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
            "source_kind IN ('pasted_law', 'uploaded_opinion', 'url_reference')",
            name="ck_lawyer_added_source_kind",
        ),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "matter_id",
            "client_request_id",
            name="uq_lawyer_added_source_matter_client_req",
        ),
    )
    op.create_index(
        op.f("ix_lawyer_added_sources_matter_id"),
        "lawyer_added_sources",
        ["matter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_lawyer_added_sources_owner_user_id"),
        "lawyer_added_sources",
        ["owner_user_id"],
        unique=False,
    )

    op.create_table(
        "lawyer_added_source_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("state_reason", sa.String(length=128), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("original_sha256", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("anchors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("currentness_state", sa.String(length=32), nullable=False),
        sa.Column("binds_state", sa.String(length=16), nullable=False),
        sa.Column("quotation_allowed", sa.Boolean(), nullable=False),
        sa.Column("export_allowed", sa.Boolean(), nullable=False),
        sa.Column("rights_note", sa.String(length=255), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("superseded_by_id", sa.String(length=32), nullable=True),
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
            "state IN ('candidate', 'needs_verification', 'verified', "
            "'restricted', 'superseded', 'withdrawn')",
            name="ck_lawyer_added_source_version_state",
        ),
        sa.CheckConstraint(
            "currentness_state IN ('in_force', 'not_in_force', 'unknown', "
            "'contested', 'partly_in_force')",
            name="ck_lawyer_added_source_version_currentness",
        ),
        sa.CheckConstraint(
            "binds_state IN ('binds', 'not_bound', 'unknown')",
            name="ck_lawyer_added_source_version_binds",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["lawyer_added_sources.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_id",
            "version_number",
            name="uq_lawyer_added_source_version_num",
        ),
    )
    op.create_index(
        op.f("ix_lawyer_added_source_versions_source_id"),
        "lawyer_added_source_versions",
        ["source_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_lawyer_added_source_versions_matter_id"),
        "lawyer_added_source_versions",
        ["matter_id"],
        unique=False,
    )

    op.create_table(
        "lawyer_source_verification_receipts",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("source_version_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("verifier_user_id", sa.String(length=32), nullable=False),
        sa.Column("verifier_display_name", sa.String(length=255), nullable=False),
        sa.Column("verifier_profile_id", sa.String(length=32), nullable=False),
        sa.Column("attested_by_kind", sa.String(length=32), nullable=False),
        sa.Column("provenance", sa.String(length=255), nullable=False),
        sa.Column("original_sha256", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("authority", sa.String(length=255), nullable=False),
        sa.Column("jurisdiction", sa.String(length=120), nullable=False),
        sa.Column("relevant_date_status", sa.String(length=64), nullable=False),
        sa.Column("completeness_attested", sa.Boolean(), nullable=False),
        sa.Column("rights_attested", sa.Boolean(), nullable=False),
        sa.Column("scope", sa.String(length=255), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("client_request_id", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.String(length=128), nullable=True),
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
            "attested_by_kind = 'human_professional'",
            name="ck_lawyer_source_receipt_human_only",
        ),
        sa.ForeignKeyConstraint(["source_version_id"], ["lawyer_added_source_versions.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["verifier_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["verifier_profile_id"], ["lawyer_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_version_id",
            "client_request_id",
            name="uq_lawyer_source_receipt_version_client_req",
        ),
    )
    op.create_index(
        op.f("ix_lawyer_source_verification_receipts_source_version_id"),
        "lawyer_source_verification_receipts",
        ["source_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_lawyer_source_verification_receipts_matter_id"),
        "lawyer_source_verification_receipts",
        ["matter_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_lawyer_source_verification_receipts_verifier_user_id"),
        "lawyer_source_verification_receipts",
        ["verifier_user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("lawyer_source_verification_receipts")
    op.drop_table("lawyer_added_source_versions")
    op.drop_table("lawyer_added_sources")
