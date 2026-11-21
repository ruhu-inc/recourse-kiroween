"""Lawyer-to-lawyer matter referrals with explicit client package approval (FR13 P1).

Accepting a professional connection never grants access to client records.
A referral requires an accepted connection AND an explicit client approval bound
to a SHA-256 package hash and revision before the receiving lawyer can observe
the referral or any approved matter facts.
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

REF_DRAFT = "draft"
REF_AWAITING_CLIENT = "awaiting_client_approval"
REF_SENT = "sent"
REF_ACCEPTED = "accepted"
REF_DECLINED = "declined"
REF_WITHDRAWN = "withdrawn"
REF_EXPIRED = "expired"

REFERRAL_STATES = (
    REF_DRAFT,
    REF_AWAITING_CLIENT,
    REF_SENT,
    REF_ACCEPTED,
    REF_DECLINED,
    REF_WITHDRAWN,
    REF_EXPIRED,
)

TERMINAL_REFERRAL_STATES = frozenset({
    REF_ACCEPTED,
    REF_DECLINED,
    REF_WITHDRAWN,
    REF_EXPIRED,
})

REFERRAL_TRANSITIONS: dict[str, frozenset[str]] = {
    REF_DRAFT: frozenset({REF_AWAITING_CLIENT, REF_WITHDRAWN, REF_EXPIRED}),
    REF_AWAITING_CLIENT: frozenset({REF_SENT, REF_DECLINED, REF_WITHDRAWN, REF_EXPIRED}),
    REF_SENT: frozenset({REF_ACCEPTED, REF_DECLINED, REF_WITHDRAWN, REF_EXPIRED}),
    REF_ACCEPTED: frozenset(),
    REF_DECLINED: frozenset(),
    REF_WITHDRAWN: frozenset(),
    REF_EXPIRED: frozenset(),
}

REFERRAL_ACTIONS = (
    "create",
    "submit",
    "client_approve",
    "client_decline",
    "accept",
    "decline",
    "withdraw",
    "expire",
)

REFERRAL_ACTOR_KINDS = (
    "referring_lawyer",
    "client",
    "receiving_lawyer",
    "system",
)


class MatterReferral(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Permissioned lawyer-to-lawyer referral bound to a client-approved package hash."""

    __tablename__ = "matter_referrals"
    __table_args__ = (
        UniqueConstraint(
            "referring_profile_id",
            "idempotency_key",
            name="uq_matter_referral_idempotency",
        ),
        Index("ix_matter_referrals_receiving_state", "receiving_profile_id", "state"),
        Index("ix_matter_referrals_referring_state", "referring_profile_id", "state"),
        Index("ix_matter_referrals_client_state", "client_user_id", "state"),
        CheckConstraint(
            "referring_profile_id <> receiving_profile_id AND revision > 0",
            name="ck_matter_referral_profiles_rev",
        ),
        CheckConstraint(
            "state IN ('draft','awaiting_client_approval','sent','accepted',"
            "'declined','withdrawn','expired')",
            name="ck_matter_referral_state",
        ),
        CheckConstraint(
            "(state NOT IN ('sent','accepted')) OR (client_approved_at IS NOT NULL)",
            name="ck_matter_referral_client_gate",
        ),
    )

    referring_profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), index=True, nullable=False
    )
    receiving_profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), index=True, nullable=False
    )
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("professional_connections.id"), index=True, nullable=False
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False
    )
    client_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    created_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )
    state: Mapped[str] = mapped_column(
        String(32), default=REF_AWAITING_CLIENT, nullable=False
    )
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Confirmed fact keys/facts, referral summary, and referral reason only.
    approved_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    client_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    client_approved_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    decision_reason_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    withdrawn_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)


class ReferralEvent(Base, IdMixin, TimestampMixin):
    """Append-only content-free transition audit and idempotency log for referrals."""

    __tablename__ = "referral_events"
    __table_args__ = (
        UniqueConstraint("referral_id", "operation_id", name="uq_referral_event_operation"),
        Index("ix_referral_events_referral_created", "referral_id", "created_at", "id"),
        CheckConstraint(
            "action IN ('create','submit','client_approve','client_decline',"
            "'accept','decline','withdraw','expire')",
            name="ck_referral_event_action",
        ),
        CheckConstraint(
            "actor_kind IN ('referring_lawyer','client','receiving_lawyer','system')",
            name="ck_referral_event_actor_kind",
        ),
    )

    referral_id: Mapped[str] = mapped_column(
        ForeignKey("matter_referrals.id"), index=True, nullable=False
    )
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    from_state: Mapped[str] = mapped_column(String(32), nullable=False)
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    actor_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    intent_hash: Mapped[str] = mapped_column(String(64), nullable=False)
