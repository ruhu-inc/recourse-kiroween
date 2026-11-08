"""Private document ingestion records (docs/10 section 3).

Every row carries owner_user_id + matter_id (the inquiry). Services filter on
both, so a cross-user or cross-matter id is indistinguishable from a missing one.
Versions, extractions, anchors and facts are append-only; deletion and
replacement invalidate dependents rather than rewriting them.
"""
from datetime import datetime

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
    state: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
