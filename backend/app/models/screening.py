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
