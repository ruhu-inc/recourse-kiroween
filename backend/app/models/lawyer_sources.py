"""Lawyer-added legal sources (legal-research Requirement 23; docs/11 s6; B21–B24).

Unverified pasted laws, uploaded opinions, and URL references stay `candidate`
with no corpus ID and no verified-law status. Only a qualified, authorised
human professional may record a verification receipt (separate from assessment
approval), and sources are strictly isolated to their matter.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

SOURCE_KINDS = ("pasted_law", "uploaded_opinion", "url_reference")
SOURCE_VERSION_STATES = (
    "candidate",
    "needs_verification",
    "verified",
    "restricted",
    "superseded",
    "withdrawn",
)
CURRENTNESS_STATES = ("in_force", "not_in_force", "unknown", "contested", "partly_in_force")
BINDS_STATES = ("binds", "not_bound", "unknown")


class LawyerAddedSource(Base, IdMixin, TimestampMixin):
    __tablename__ = "lawyer_added_sources"
    __table_args__ = (
        CheckConstraint(
            "source_kind IN ('pasted_law', 'uploaded_opinion', 'url_reference')",
            name="ck_lawyer_added_source_kind",
        ),
        UniqueConstraint(
            "matter_id",
            "client_request_id",
            name="uq_lawyer_added_source_matter_client_req",
        ),
    )

    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    submitted_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    organisation_id: Mapped[str | None] = mapped_column(
        ForeignKey("organisations.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # Stored as opaque unreviewed metadata; never fetched automatically.
    submitted_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    jurisdiction: Mapped[str | None] = mapped_column(String(120), nullable=True)
    authority_kind: Mapped[str | None] = mapped_column(String(120), nullable=True)
    scope_label: Mapped[str] = mapped_column(String(255), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    client_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class LawyerAddedSourceVersion(Base, IdMixin, TimestampMixin):
    __tablename__ = "lawyer_added_source_versions"
    __table_args__ = (
        CheckConstraint(
            "state IN ('candidate', 'needs_verification', 'verified', "
            "'restricted', 'superseded', 'withdrawn')",
            name="ck_lawyer_added_source_version_state",
        ),
        CheckConstraint(
            "currentness_state IN ('in_force', 'not_in_force', 'unknown', "
            "'contested', 'partly_in_force')",
            name="ck_lawyer_added_source_version_currentness",
        ),
        CheckConstraint(
            "binds_state IN ('binds', 'not_bound', 'unknown')",
            name="ck_lawyer_added_source_version_binds",
        ),
        UniqueConstraint(
            "source_id",
            "version_number",
            name="uq_lawyer_added_source_version_num",
        ),
    )

    source_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_added_sources.id"), nullable=False, index=True
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="candidate")
    state_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Cleared to NULL when withdrawn so text is not re-served.
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    anchors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    currentness_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    binds_state: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    quotation_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    export_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rights_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    superseded_by_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class LawyerSourceVerificationReceipt(Base, IdMixin, TimestampMixin):
    __tablename__ = "lawyer_source_verification_receipts"
    __table_args__ = (
        CheckConstraint(
            "attested_by_kind = 'human_professional'",
            name="ck_lawyer_source_receipt_human_only",
        ),
        UniqueConstraint(
            "source_version_id",
            "client_request_id",
            name="uq_lawyer_source_receipt_version_client_req",
        ),
    )

    source_version_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_added_source_versions.id"), nullable=False, index=True
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    verifier_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    verifier_display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    verifier_profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), nullable=False
    )
    # DB-enforced: models may never write a verification attestation.
    attested_by_kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="human_professional"
    )
    provenance: Mapped[str] = mapped_column(String(255), nullable=False)
    original_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    authority: Mapped[str] = mapped_column(String(255), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(120), nullable=False)
    relevant_date_status: Mapped[str] = mapped_column(String(64), nullable=False)
    completeness_attested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rights_attested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scope: Mapped[str] = mapped_column(String(255), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
