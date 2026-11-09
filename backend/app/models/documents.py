"""Private document ingestion records (docs/10 section 3).

Every row carries owner_user_id + matter_id (the inquiry). Services filter on
both, so a cross-user or cross-matter id is indistinguishable from a missing one.
Versions, extractions, anchors and facts are append-only; deletion and
replacement invalidate dependents rather than rewriting them.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin


class PrivateDocument(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "private_documents"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    # active | tombstoned. A tombstone is permanent: nothing may resurrect content.
    state: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    tombstoned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PrivateDocumentVersion(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "private_document_versions"
    __table_args__ = (
        Index(
            "uq_doc_version_dedupe", "document_id", "sha256",
            unique=True,
            postgresql_where=text(
                "state NOT IN ('rejected', 'failed') AND NOT superseded"),
        ),
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("private_documents.id"), index=True, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    detected_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # uploading|quarantined|scanning|extracting|needs_confirmation|ready|partial|rejected|failed
    state: Mapped[str] = mapped_column(String(24), default="uploading", nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("private_document_versions.id"), nullable=True)
    superseded: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false")
    # retained | tombstoned | invalidated
    retention_state: Mapped[str] = mapped_column(String(16), default="retained", nullable=False)
    scan_result_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scan_verdict: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Display only; never logged and never placed in URLs or errors.
    client_label_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ExtractionVersion(Base, IdMixin, TimestampMixin):
    __tablename__ = "document_extraction_versions"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("private_document_versions.id"), index=True, nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(64), nullable=False)
    ocr_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pages_attempted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pages_recovered: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    missing_pages: Mapped[list[int]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # complete | partial | needs_confirmation | invalidated
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    has_tracked_changes: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false")
    has_comments: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default="false")
    # Canonical UTF-8 text the anchors' byte ranges index into.
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Revision map (docs/11 s4): {"schema": 1, "revisions": [...]} for formats whose
    # tracked changes are parsed (DOCX). NULL means revisions could not be mapped.
    revision_map: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class PrivateDocumentAnchor(Base, IdMixin, TimestampMixin):
    __tablename__ = "private_document_anchors"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    extraction_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_extraction_versions.id"), index=True, nullable=False)
    block_kind: Mapped[str] = mapped_column(String(16), nullable=False)  # paragraph|table_cell
    block_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_start: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_end: Mapped[int] = mapped_column(Integer, nullable=False)
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox: Mapped[list[float] | None] = mapped_column(JSONB, nullable=True)
    printed_page_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    valid: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, server_default="true")


class DocumentFact(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "document_facts"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    anchor_id: Mapped[str] = mapped_column(
        ForeignKey("private_document_anchors.id"), index=True, nullable=False)
    assertion: Mapped[str] = mapped_column(Text, nullable=False)
    # contract_language | event_occurred: contract text is not proof an event happened.
    assertion_kind: Mapped[str] = mapped_column(
        String(24), default="contract_language", nullable=False)
    # candidate | confirmed | superseded | rejected | invalidated
    state: Mapped[str] = mapped_column(String(16), default="candidate", nullable=False)
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_facts.id"), nullable=True)
    uncertainty: Mapped[float | None] = mapped_column(Float, nullable=True)


class ReviewScope(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "document_review_scopes"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    document_version_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    represented_party: Mapped[str | None] = mapped_column(String(255), nullable=True)
    jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_depth: Mapped[str | None] = mapped_column(String(32), nullable=True)
    exclusions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    missing_schedules: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Selected DocumentReadingVersion / ContractSetVersion (docs/10 s7, docs/11 s4).
    reading_version_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    contract_set_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("contract_set_versions.id"), nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="active", nullable=False)


# Reading/contract-set lifecycle. `unconfirmed` is a recorded selection; only
# `confirmed` readings may be bound by an assessment. `superseded` is replaced by
# a newer selection; `invalidated` lost its file, extraction or a member.
LIVE_STATES = ("unconfirmed", "confirmed")


class DocumentReadingVersion(Base, IdMixin, TimestampMixin, RevisionMixin):
    """The owner's selected interpretation of one extraction (docs/11 s4).

    Append-only: a new selection supersedes the old one; hashes bind the view."""

    __tablename__ = "document_reading_versions"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "client_request_id", name="uq_reading_request"),
        Index(
            "uq_reading_live_version", "document_version_id", unique=True,
            postgresql_where=text("state IN ('unconfirmed', 'confirmed')"),
        ),
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("private_documents.id"), index=True, nullable=False)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("private_document_versions.id"), index=True, nullable=False)
    extraction_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_extraction_versions.id"), index=True, nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    extraction_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_map_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # as_authored | proposed_changes_applied | proposed_changes_rejected | confirmed_clean_copy
    view: Mapped[str] = mapped_column(String(32), nullable=False)
    selected_revision_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    detected_features: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    omitted_features: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    unsupported_features: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Author/timestamp metadata copied from the document: UNVERIFIED.
    revision_metadata: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    alternative_anchor_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    reading_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # unconfirmed | confirmed | superseded | invalidated
    state: Mapped[str] = mapped_column(String(16), default="unconfirmed", nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmed_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_reading_versions.id"), nullable=True)


class ContractSetVersion(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Selected readings that together form the agreement under review (docs/11 s4).

    The newest upload never controls by itself: precedence exists only as
    user-confirmed assertions, and what is unknown stays a gap or a conflict."""

    __tablename__ = "contract_set_versions"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "client_request_id", name="uq_contract_set_request"),
        Index(
            "uq_contract_set_live_matter", "matter_id", unique=True,
            postgresql_where=text("state IN ('unconfirmed', 'confirmed')"),
        ),
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    assertions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    gaps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    unresolved_conflicts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="unconfirmed", nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmed_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("contract_set_versions.id"), nullable=True)


class ContractSetMember(Base, IdMixin, TimestampMixin):
    __tablename__ = "contract_set_members"
    __table_args__ = (
        UniqueConstraint("contract_set_id", "reading_version_id", name="uq_set_member"),
    )
    contract_set_id: Mapped[str] = mapped_column(
        ForeignKey("contract_set_versions.id"), index=True, nullable=False)
    reading_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_reading_versions.id"), index=True, nullable=False)
    reading_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # main | schedule | amendment | side_letter
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # Short user label such as "Schedule A"; used only to match references.
    label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
