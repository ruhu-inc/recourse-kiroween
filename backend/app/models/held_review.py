"""Held legal assessment review handoff model (legal-research 7.4, runtime 18 / RDA21).

When a legal research run ends with outcome ``lawyer_review``, the full held
assessment stays private and only a reduced client view is exposed. A
``HeldAssessmentReviewRequest`` binds the exact assessment revision hash,
release decision hash, evidence and reading hashes, admission decision id,
exact client-bound reply hash, required reviewer scope, and recheck token.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

HELD_REVIEW_STATES = ("pending", "approved", "rejected", "invalidated", "expired")


class HeldAssessmentReviewRequest(Base, IdMixin, TimestampMixin):
    """Exact reviewer handoff for a held legal assessment (RDA21, Req 37)."""

    __tablename__ = "held_assessment_review_requests"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'approved', 'rejected', 'invalidated', 'expired')",
            name="ck_held_assessment_review_state",
        ),
        Index("ix_held_review_matter_state", "matter_id", "state"),
        Index("ix_held_review_assessment", "assessment_revision_id"),
    )

    assessment_revision_id: Mapped[str] = mapped_column(
        ForeignKey("legal_assessment_revisions.id"), nullable=False,
    )
    assessment_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    release_decision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    recipient_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True,
    )
    evidence_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reading_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    admission_decision_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    required_reviewer_scope: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False,
    )
    recheck_token: Mapped[str] = mapped_column(String(64), nullable=False)
    client_reduced_view: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False,
    )
    exact_reply_text: Mapped[str] = mapped_column(Text, nullable=False)
    exact_reply_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    assigned_reviewer_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True,
    )
    state: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    decided_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True,
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    invalidation_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
