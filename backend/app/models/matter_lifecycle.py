"""Owner-only revisioned Matter export packages and atomic deletion ledgers.

Every row is strictly owner-scoped and bound to a Matter revision or deletion
generation. Deletion ledgers and intents store only content-free retention
classes, status and receipts — never deleted narratives, fact values or
document filenames.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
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

EXPORT_FORMAT_VERSION = "matter-export-1"


class MatterExportPackage(Base, IdMixin, TimestampMixin):
    """Immutable owner-only Matter export bound to one exact Matter revision."""

    __tablename__ = "matter_export_packages"
    __table_args__ = (
        CheckConstraint(
            "state IN ('preparing', 'ready', 'stale', 'failed')",
            name="ck_matter_export_state",
        ),
        CheckConstraint("matter_revision > 0", name="ck_matter_export_revision"),
    )

    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False
    )
    matter_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="preparing", nullable=False)
    format_version: Mapped[str] = mapped_column(
        String(32), default=EXPORT_FORMAT_VERSION, nullable=False
    )
    exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    package_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    package_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    package_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    stale_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)


class MatterDeletionRequest(Base, IdMixin, TimestampMixin):
    """Content-free ledger for one atomic Matter deletion generation."""

    __tablename__ = "matter_deletion_requests"
    __table_args__ = (
        UniqueConstraint("matter_id", "deletion_generation", name="uq_matter_deletion_gen"),
        CheckConstraint(
            "state IN ('pending', 'completed')",
            name="ck_matter_deletion_state",
        ),
        CheckConstraint("deletion_generation > 0", name="ck_matter_deletion_gen"),
    )

    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False
    )
    deletion_generation: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    committed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outstanding_retention_classes: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    retained_windows: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )


class MatterDeletionIntent(Base, IdMixin, TimestampMixin):
    """Idempotent post-commit deletion intent per generation and target."""

    __tablename__ = "matter_deletion_intents"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_matter_deletion_intent_idem"),
        CheckConstraint(
            "status IN ('pending', 'acknowledged', 'failed')",
            name="ck_matter_deletion_intent_status",
        ),
    )

    deletion_request_id: Mapped[str] = mapped_column(
        ForeignKey("matter_deletion_requests.id"), index=True, nullable=False
    )
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False
    )
    deletion_generation: Mapped[int] = mapped_column(Integer, nullable=False)
    target: Mapped[str] = mapped_column(String(48), nullable=False)
    retention_class: Mapped[str] = mapped_column(String(48), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    receipt_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
