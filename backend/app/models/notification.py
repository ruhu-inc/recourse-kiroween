"""Durable in-app notification record (operations Requirement 35, task 17.1).

Stores only safe metadata: notification type, authorised recipient principal,
opaque protected object id, safe status code, creation time, read time and a
stable deduplication key. Never stores party names, client names, matter
narratives, fact values, document names, quotes, drafts or package content.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, _now

SCREENING_REQUESTED = "screening_requested"
SCREENING_UPDATED = "screening_updated"
EXACT_CONSENT_REQUESTED = "exact_consent_requested"
REQUEST_HELD = "request_held"
REVIEW_NEEDED = "review_needed"
CONSULTATION_UPDATE = "consultation_update"
VERIFICATION_DECIDED = "verification_decided"

NOTIFICATION_TYPES = (
    SCREENING_REQUESTED,
    SCREENING_UPDATED,
    EXACT_CONSENT_REQUESTED,
    REQUEST_HELD,
    REVIEW_NEEDED,
    CONSULTATION_UPDATE,
    VERIFICATION_DECIDED,
)

OBJ_MATTER = "matter"
OBJ_TASK = "task"
OBJ_SCREENING = "screening"
OBJ_DISCLOSURE_REQUEST = "disclosure_request"
OBJ_REVIEW = "review"
OBJ_THREAD = "thread"
OBJ_CONSULTATION = "consultation"
OBJ_REFERRAL = "referral"
OBJ_BILLING = "billing"
OBJ_VERIFICATION = "verification"

OBJECT_TYPES = (
    OBJ_MATTER,
    OBJ_TASK,
    OBJ_SCREENING,
    OBJ_DISCLOSURE_REQUEST,
    OBJ_REVIEW,
    OBJ_THREAD,
    OBJ_CONSULTATION,
    OBJ_REFERRAL,
    OBJ_BILLING,
    OBJ_VERIFICATION,
)


class InAppNotification(Base, IdMixin):
    """One durable, content-free in-app notification row."""

    __tablename__ = "in_app_notifications"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_in_app_notifications_dedup_key"),
        Index("ix_in_app_notifications_principal_created", "principal_id", "created_at", "id"),
        Index("ix_in_app_notifications_object", "object_type", "object_id"),
        CheckConstraint(
            "notification_type IN ('screening_requested','screening_updated',"
            "'exact_consent_requested','request_held','review_needed','consultation_update',"
            "'verification_decided')",
            name="ck_in_app_notifications_type",
        ),
        CheckConstraint(
            "object_type IN ('matter','task','screening','disclosure_request',"
            "'review','thread','consultation','referral','billing','verification')",
            name="ck_in_app_notifications_object_type",
        ),
    )

    principal_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    notification_type: Mapped[str] = mapped_column(String(48), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[str] = mapped_column(String(32), nullable=False)
    status_code: Mapped[str] = mapped_column(String(48), nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
