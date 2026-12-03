"""Long-term memory item contract, partitions, embeddings, and tombstones (R11).

Implements the five P0 memory classes (profile, matter, task,
professional_knowledge, source) with strict partition boundaries, six lifecycle
states (candidate, active, disputed, superseded, expired, deleted), derived
artifact links, and content-free tombstones for forgetting.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

MEMORY_CLASSES = (
    "profile",
    "matter",
    "task",
    "professional_knowledge",
    "source",
)
MEMORY_STATES = (
    "candidate",
    "active",
    "disputed",
    "superseded",
    "expired",
    "deleted",
)
CONFIRMATION_STATES = ("candidate", "confirmed")
MEMORY_ORIGINS = (
    "user_assertion",
    "extracted",
    "inferred",
    "peer_claim",
    "retrieval",
    "runtime",
    "owner_publication",
)
SENSITIVITIES = ("ordinary", "sensitive", "restricted")
RETENTION_STATES = ("normal", "retained", "erased")
TOMBSTONE_STATUSES = ("excluded", "erased", "backup_window", "complete")


class AgentMemoryItem(Base, IdMixin, TimestampMixin):
    """One durable remembered statement with owner, class, provenance and lifecycle."""

    __tablename__ = "agent_memory_items"
    __table_args__ = (
        CheckConstraint(
            "memory_class IN ('profile', 'matter', 'task', 'professional_knowledge', 'source')",
            name="ck_memory_class",
        ),
        CheckConstraint(
            "state IN ('candidate', 'active', 'disputed', 'superseded', 'expired', 'deleted')",
            name="ck_memory_state",
        ),
        CheckConstraint(
            "confirmation_state IN ('candidate', 'confirmed')",
            name="ck_memory_confirmation_state",
        ),
        CheckConstraint(
            "origin IN ('user_assertion', 'extracted', 'inferred', 'peer_claim', "
            "'retrieval', 'runtime', 'owner_publication')",
            name="ck_memory_origin",
        ),
        CheckConstraint(
            "sensitivity IN ('ordinary', 'sensitive', 'restricted')",
            name="ck_memory_sensitivity",
        ),
        CheckConstraint(
            "retention_state IN ('normal', 'retained', 'erased')",
            name="ck_memory_retention_state",
        ),
        CheckConstraint(
            "memory_class <> 'matter' OR inquiry_id IS NOT NULL",
            name="ck_memory_matter_requires_inquiry",
        ),
        CheckConstraint(
            "memory_class <> 'source' OR provenance_event_id IS NOT NULL",
            name="ck_memory_source_requires_provenance",
        ),
        UniqueConstraint("owner_user_id", "id", "revision", name="uq_memory_owner_id_revision"),
        Index(
            "uq_memory_fact_id",
            "fact_id",
            unique=True,
            postgresql_where=text("fact_id IS NOT NULL"),
        ),
        Index(
            "uq_memory_supersedes_id",
            "supersedes_id",
            unique=True,
            postgresql_where=text("supersedes_id IS NOT NULL"),
        ),
        Index("ix_memory_owner_class_state", "owner_user_id", "memory_class", "state"),
        Index("ix_memory_inquiry_state", "inquiry_id", "state"),
    )

    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False,
    )
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True,
    )
    inquiry_id: Mapped[str | None] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=True,
    )
    fact_id: Mapped[str | None] = mapped_column(
        ForeignKey("facts.id"), nullable=True,
    )
    memory_class: Mapped[str] = mapped_column(String(32), nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmation_state: Mapped[str] = mapped_column(
        String(32), default="candidate", nullable=False,
    )
    state: Mapped[str] = mapped_column(String(32), default="candidate", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[str | None] = mapped_column(Text, default="{}", nullable=True)
    provenance_event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_turn_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversation_turns.id"), nullable=True,
    )
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_pointer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attributed_to_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True,
    )
    sensitivity: Mapped[str] = mapped_column(
        String(32), default="ordinary", server_default="ordinary", nullable=False,
    )
    retention_state: Mapped[str] = mapped_column(
        String(32), default="normal", server_default="normal", nullable=False,
    )
    applicable_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    review_by: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    supersedes_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_memory_items.id"), nullable=True,
    )


class MemoryRevision(Base, IdMixin):
    """Append-only audit trail of memory item lifecycle transitions."""

    __tablename__ = "memory_revisions"
    __table_args__ = (
        Index("ix_memory_revisions_item", "item_id", "revision"),
    )

    item_id: Mapped[str] = mapped_column(
        ForeignKey("agent_memory_items.id"), nullable=False,
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class MemoryDependency(Base, IdMixin):
    """Links a memory item to a dependent record or matter using it."""

    __tablename__ = "memory_dependencies"
    __table_args__ = (
        UniqueConstraint(
            "item_id", "dependent_type", "dependent_id", name="uq_memory_dependency",
        ),
    )

    item_id: Mapped[str] = mapped_column(
        ForeignKey("agent_memory_items.id"), index=True, nullable=False,
    )
    inquiry_id: Mapped[str | None] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=True,
    )
    dependent_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dependent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class MemoryEmbedding(Base, IdMixin, TimestampMixin):
    """Derived retrieval embedding bound to one active memory item revision.

    An embedding is a retrieval aid only, never proof that a fact is true.
    Deleted atomically when its item is forgotten or superseded.
    """

    __tablename__ = "memory_embeddings"
    __table_args__ = (
        UniqueConstraint("item_id", "embedding_model", name="uq_memory_embedding_item_model"),
    )

    item_id: Mapped[str] = mapped_column(
        ForeignKey("agent_memory_items.id"), index=True, nullable=False,
    )
    item_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    # JSON-encoded float vector for deterministic cosine similarity scoring.
    vector_json: Mapped[str] = mapped_column(Text, nullable=False)


class MemoryTombstone(Base, IdMixin):
    """Content-free forgetting record. Never stores forgotten values or quotes."""

    __tablename__ = "memory_tombstones"
    __table_args__ = (
        UniqueConstraint("item_id", name="uq_memory_tombstone_item"),
        CheckConstraint(
            "status IN ('excluded', 'erased', 'backup_window', 'complete')",
            name="ck_memory_tombstone_status",
        ),
    )

    item_id: Mapped[str] = mapped_column(
        ForeignKey("agent_memory_items.id"), nullable=False,
    )
    memory_class: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False,
    )
    inquiry_id: Mapped[str | None] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=True,
    )
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    retention_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    backup_expiry_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class MemoryPreference(Base, TimestampMixin):
    """Owner-level memory control: toggle cross-session preference memory (R22.6)."""

    __tablename__ = "memory_preferences"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    cross_session_preferences_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False,
    )
