"""Recipient-specific conflict screening (R24, docs/11 section 3, task 8.10).

A screening is bound to ONE recipient professional/firm agent and ONE matter. It
holds the minimum identifying data the client consented to share for screening
only (party names and roles). That consent is a separate row from any substantive
disclosure mandate. Party names live only in `package`; they are never logged, put
in URLs or error text.

Only a human with the screening permission can move a screening to `cleared`
(enforced by the service and by `ck_screening_cleared_by_human`).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin

NOT_STARTED = "not_started"
REQUESTED = "requested"
IN_REVIEW = "in_review"
CLEARED = "cleared"
CONFLICT = "conflict"
NEEDS_INFORMATION = "needs_information"
EXPIRED = "expired"
WITHDRAWN = "withdrawn"
STATES = (NOT_STARTED, REQUESTED, IN_REVIEW, CLEARED, CONFLICT, NEEDS_INFORMATION, EXPIRED,
          WITHDRAWN)
TERMINAL = frozenset({CONFLICT, EXPIRED, WITHDRAWN})
ACTIVE = frozenset({REQUESTED, IN_REVIEW, NEEDS_INFORMATION, CLEARED})

TRANSITIONS: dict[str, frozenset[str]] = {
    NOT_STARTED: frozenset({REQUESTED}),
    REQUESTED: frozenset({IN_REVIEW, WITHDRAWN, EXPIRED}),
    IN_REVIEW: frozenset({CLEARED, CONFLICT, NEEDS_INFORMATION, WITHDRAWN, EXPIRED}),
    NEEDS_INFORMATION: frozenset({WITHDRAWN, EXPIRED}),
    # A firm may revoke a clearance (conflict found later); the client may withdraw.
    CLEARED: frozenset({CONFLICT, EXPIRED, WITHDRAWN}),
    CONFLICT: frozenset(),
    EXPIRED: frozenset(),
    WITHDRAWN: frozenset(),
}


class ConflictScreening(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "conflict_screenings"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "client_request_id", name="uq_screening_request"),
        Index("ix_screening_matter_recipient", "matter_id", "recipient_agent_id"),
        Index("ix_screening_recipient_state", "recipient_agent_id", "state"),
        CheckConstraint(
            "state IN ('not_started','requested','in_review','cleared','conflict',"
            "'needs_information','expired','withdrawn')", name="ck_screening_state"),
        # No model, timeout or system path may record a clearance.
        CheckConstraint(
            "state <> 'cleared' OR (decided_by_user_id IS NOT NULL AND expires_at IS NOT NULL)",
            name="ck_screening_cleared_by_human"),
        Index("uq_screening_open_package", "matter_id", "recipient_agent_id", "package_hash",
              unique=True, postgresql_where=text(
                  "state IN ('requested','in_review','needs_information','cleared')")),
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default=NOT_STARTED, nullable=False)
    # The minimal party package the client approved: {"purpose", "parties": [...]}.
    package: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Pending screenings lapse; a clearance lasts until the screener's expiry.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    consent_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Task 4.1: recorded Clearance intake scope (consent may narrow, never widen).
    permitted_purpose: Mapped[str | None] = mapped_column(String(128), nullable=True)
    permitted_roles: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    permitted_field_classes: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    files_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class ScreeningRead(Base, IdMixin):
    """Content-free audit record of every Screener package read (Task 4.4 / Req 6.6)."""

    __tablename__ = "screening_reads"
    __table_args__ = (
        Index("ix_screening_reads_screening_at", "screening_id", "read_at"),
    )
    screening_id: Mapped[str] = mapped_column(
        ForeignKey("conflict_screenings.id"), index=True, nullable=False
    )
    reader_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    screening_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    read_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class ScreeningConsent(Base, IdMixin, TimestampMixin):
    """The client's approval to share the minimal package for SCREENING ONLY.
    It authorises no substantive disclosure and is never reused for one."""
    __tablename__ = "screening_consents"
    __table_args__ = (
        CheckConstraint("purpose = 'conflict_screening_only'", name="ck_consent_purpose"),
    )
    screening_id: Mapped[str] = mapped_column(
        ForeignKey("conflict_screenings.id"), index=True, nullable=False)
    grantor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(
        String(32), default="conflict_screening_only", nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScreeningEvent(Base, IdMixin, TimestampMixin):
    """Append-only transition log. Holds codes and actors only, never party data."""
    __tablename__ = "screening_events"
    __table_args__ = (
        UniqueConstraint("screening_id", "operation_id", name="uq_screening_operation"),
    )
    screening_id: Mapped[str] = mapped_column(
        ForeignKey("conflict_screenings.id"), index=True, nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    from_state: Mapped[str] = mapped_column(String(24), nullable=False)
    to_state: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    intent_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class DisclosureRequest(Base, IdMixin, TimestampMixin):
    """Owner-private package. Approval binds one message to one clearance revision."""
    __tablename__ = "disclosure_requests"
    __table_args__ = (UniqueConstraint("thread_id", "client_message_id",
                                       name="uq_disclosure_request_message"),)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    recipient_agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"))
    mandate_id: Mapped[str] = mapped_column(ForeignKey("agent_mandates.id"))
    thread_id: Mapped[str] = mapped_column(ForeignKey("network_threads.id"))
    client_message_id: Mapped[str] = mapped_column(String)
    package: Mapped[dict[str, Any]] = mapped_column(JSONB)
    package_hash: Mapped[str] = mapped_column(String(64))
    screening_id: Mapped[str | None] = mapped_column(ForeignKey("conflict_screenings.id"))
    screening_revision: Mapped[int | None]
    reply_scope: Mapped[str | None] = mapped_column(String(32))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


HELD_STATES = (
    "held",
    "release_queued",
    "released",
    "withdrawn",
    "revoked",
    "cancelled",
    "expired",
)
HELD_TERMINAL = frozenset({"released", "withdrawn", "revoked", "cancelled", "expired"})
HELD_NON_TERMINAL = frozenset({"held", "release_queued"})


class SubstantiveConsent(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Separate post-Clearance client Substantive consent (Requirements 11, 12, 22.8).

    Binds one exact Matter, Recipient, Clearance revision, purpose, permitted fields,
    fact keys, immutable file/excerpt membership, package hash/revision, reply scope,
    and expiry. Never substitutes for or mutates ConflictScreening.
    """

    __tablename__ = "substantive_consents"
    __table_args__ = (
        Index("ix_substantive_consent_matter_recipient", "matter_id", "recipient_agent_id"),
        Index("ix_substantive_consent_owner", "owner_user_id"),
    )

    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    screening_id: Mapped[str] = mapped_column(
        ForeignKey("conflict_screenings.id"), nullable=False
    )
    screening_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(String(128), nullable=False)
    permitted_fields: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    fact_keys: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    file_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    excerpt_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    package_revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reply_scope: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consent_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class HeldRequest(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Sender-principal owner-scoped quarantine for requests held until the exact Gate opens
    (Requirements 10, 13).

    Before the Gate opens, confidential payload, facts, files, and excerpts remain ONLY
    in this sender-owned row. Any Recipient-side reference uses the random, content-free
    `opaque_reference`.
    """

    __tablename__ = "held_requests"
    __table_args__ = (
        UniqueConstraint("thread_id", "client_message_id", name="uq_held_request_message"),
        UniqueConstraint("opaque_reference", name="uq_held_request_opaque_ref"),
        Index("ix_held_requests_matter_recipient", "matter_id", "recipient_agent_id"),
        Index("ix_held_requests_state", "state"),
        CheckConstraint(
            "state IN ('held','release_queued','released','withdrawn','revoked','cancelled',"
            "'expired')",
            name="ck_held_request_state",
        ),
    )

    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    sender_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), index=True, nullable=False
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    thread_id: Mapped[str] = mapped_column(ForeignKey("network_threads.id"), nullable=False)
    client_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    mandate_id: Mapped[str] = mapped_column(ForeignKey("agent_mandates.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("durable_tasks.id"), nullable=True)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str] = mapped_column(String(128), nullable=False)
    quarantined_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    fact_keys: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    file_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    excerpt_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    opaque_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="held", nullable=False)
    budget_reserved: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    released_message_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    release_outbox_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminal_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
