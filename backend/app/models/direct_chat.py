"""Direct client-to-professional chat previews, immutable grants, and held quarantine (R26).

A Direct-chat grant is disclosure authority for one bound workflow, never
substantive consent. Once created it is immutable; only revocation or expiry
changes its state. Confidential direct-entry payloads remain under the client
principal until the screening Gate opens.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

DIRECT_CHAT_PREVIEW_STATES = ("open", "consumed", "stale")
DIRECT_CHAT_GRANT_STATES = ("active", "revoked", "expired")
DIRECT_CHAT_HELD_STATES = ("held", "released", "cancelled")


class DirectChatPreview(Base, IdMixin, TimestampMixin):
    """Exact entry summary shown to the client before confirming a direct chat (R26.1)."""

    __tablename__ = "direct_chat_previews"
    __table_args__ = (
        CheckConstraint(
            "state IN ('open', 'consumed', 'stale')",
            name="ck_direct_chat_preview_state",
        ),
        Index("ix_direct_chat_preview_owner_matter", "owner_user_id", "matter_id"),
    )

    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False,
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False,
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False,
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    permitted_fields: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    permitted_fact_keys: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    selected_file_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    selected_excerpt_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    package_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    preview_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="open", nullable=False)


class DirectChatGrant(Base, IdMixin, TimestampMixin):
    """Immutable direct-chat workflow grant bound to exact entry values (R26.2)."""

    __tablename__ = "direct_chat_grants"
    __table_args__ = (
        CheckConstraint(
            "state IN ('active', 'revoked', 'expired')",
            name="ck_direct_chat_grant_state",
        ),
        CheckConstraint("max_messages >= 0 AND messages_used >= 0", name="ck_direct_chat_budget"),
        UniqueConstraint("thread_id", name="uq_direct_chat_grant_thread"),
        UniqueConstraint("preview_id", name="uq_direct_chat_grant_preview"),
        Index("ix_direct_chat_grant_owner_matter", "owner_user_id", "matter_id"),
    )

    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False,
    )
    initiator_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False,
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False,
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False,
    )
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("network_threads.id"), nullable=False,
    )
    preview_id: Mapped[str | None] = mapped_column(
        ForeignKey("direct_chat_previews.id"), nullable=True,
    )
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("durable_tasks.id"), nullable=True,
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    permitted_fields: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    permitted_fact_keys: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    selected_file_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    selected_excerpt_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    grant_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    max_messages: Mapped[int] = mapped_column(
        Integer, default=20, server_default="20", nullable=False,
    )
    messages_used: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False,
    )


class DirectChatHeldMessage(Base, IdMixin, TimestampMixin):
    """Owner-private quarantine for direct-chat messages while the Gate is closed (R26.6)."""

    __tablename__ = "direct_chat_held_messages"
    __table_args__ = (
        CheckConstraint(
            "state IN ('held', 'released', 'cancelled')",
            name="ck_direct_chat_held_state",
        ),
        UniqueConstraint("thread_id", "client_message_id", name="uq_direct_chat_held_msg"),
    )

    grant_id: Mapped[str] = mapped_column(
        ForeignKey("direct_chat_grants.id"), index=True, nullable=False,
    )
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False,
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False,
    )
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("network_threads.id"), nullable=False,
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False,
    )
    client_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    message_type: Mapped[str] = mapped_column(String(48), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="held", nullable=False)
    released_message_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=True,
    )
