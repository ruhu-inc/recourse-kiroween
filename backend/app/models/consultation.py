"""Consultation package, delivered Recipient inbox item, and append-only event models
(screening-and-consultation group 5, tasks 5.1-5.6; Requirements 14-19).

Confidential package content stays strictly owner-private on `ConsultationPackage`
until the fenced outbox dispatcher verifies the exact Gate and materialises one
`ConsultationInboxItem` for the Recipient. No status creates a calendar booking or
legal engagement.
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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin

PKG_DRAFT = "draft"
PKG_APPROVED = "approved"
PKG_DELIVERED = "delivered"
PKG_ACCEPTED = "accepted_request"
PKG_DECLINED = "declined_request"
PKG_INFO_REQUESTED = "info_requested"
PKG_WITHDRAWN = "withdrawn"
PKG_INVALIDATED = "invalidated"
PKG_EXPIRED = "expired"

CONSULTATION_STATES = (
    PKG_DRAFT,
    PKG_APPROVED,
    PKG_DELIVERED,
    PKG_ACCEPTED,
    PKG_DECLINED,
    PKG_INFO_REQUESTED,
    PKG_WITHDRAWN,
    PKG_INVALIDATED,
    PKG_EXPIRED,
)

TERMINAL_CONSULTATION_STATES = frozenset(
    {PKG_ACCEPTED, PKG_DECLINED, PKG_INFO_REQUESTED, PKG_WITHDRAWN, PKG_INVALIDATED, PKG_EXPIRED}
)

CONSULTATION_TRANSITIONS: dict[str, frozenset[str]] = {
    PKG_DRAFT: frozenset({PKG_APPROVED, PKG_WITHDRAWN, PKG_INVALIDATED, PKG_EXPIRED}),
    PKG_APPROVED: frozenset({PKG_DELIVERED, PKG_WITHDRAWN, PKG_INVALIDATED, PKG_EXPIRED}),
    PKG_DELIVERED: frozenset(
        {
            PKG_ACCEPTED,
            PKG_DECLINED,
            PKG_INFO_REQUESTED,
            PKG_WITHDRAWN,
            PKG_INVALIDATED,
            PKG_EXPIRED,
        }
    ),
    PKG_ACCEPTED: frozenset(),
    PKG_DECLINED: frozenset(),
    PKG_INFO_REQUESTED: frozenset(),
    PKG_WITHDRAWN: frozenset(),
    PKG_INVALIDATED: frozenset(),
    PKG_EXPIRED: frozenset(),
}


class ConsultationPackage(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Owner-private consultation brief and final package bound to one Recipient."""

    __tablename__ = "consultation_packages"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "client_request_id", name="uq_consultation_pkg_request"),
        Index("ix_consultation_pkg_matter_recipient", "matter_id", "recipient_agent_id"),
        CheckConstraint(
            "state IN ('draft','approved','delivered','accepted_request','declined_request',"
            "'info_requested','withdrawn','invalidated','expired')",
            name="ck_consultation_package_state",
        ),
    )

    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(128), nullable=False)
    fields: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    # Client-private brief (confirmed facts + open questions only; never candidate/superseded).
    brief: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default=PKG_DRAFT, nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    screening_id: Mapped[str | None] = mapped_column(
        ForeignKey("conflict_screenings.id"), nullable=True
    )
    screening_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consent_id: Mapped[str | None] = mapped_column(
        ForeignKey("substantive_consents.id"), nullable=True
    )
    consent_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outbox_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("outbox_events.id"), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decision_reason_code: Mapped[str | None] = mapped_column(String(48), nullable=True)


class ConsultationInboxItem(Base, IdMixin, TimestampMixin):
    """Recipient-console entry created ONLY after the fenced outbox verifies the Gate."""

    __tablename__ = "consultation_inbox_items"
    __table_args__ = (
        UniqueConstraint("package_id", name="uq_consultation_inbox_package"),
        Index("ix_consultation_inbox_recipient_state", "recipient_agent_id", "state"),
        CheckConstraint(
            "state IN ('pending','accepted_request','declined_request','info_requested',"
            "'invalidated')",
            name="ck_consultation_inbox_state",
        ),
    )

    package_id: Mapped[str] = mapped_column(
        ForeignKey("consultation_packages.id"), nullable=False
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), index=True, nullable=False
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    package_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivery_receipt_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decision_reason_code: Mapped[str | None] = mapped_column(String(48), nullable=True)


class ConsultationEvent(Base, IdMixin, TimestampMixin):
    """Append-only content-free transition audit log for consultations."""

    __tablename__ = "consultation_events"
    __table_args__ = (
        UniqueConstraint("package_id", "operation_id", name="uq_consultation_operation"),
    )

    package_id: Mapped[str] = mapped_column(
        ForeignKey("consultation_packages.id"), index=True, nullable=False
    )
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    from_state: Mapped[str] = mapped_column(String(24), nullable=False)
    to_state: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    intent_hash: Mapped[str] = mapped_column(String(64), nullable=False)
