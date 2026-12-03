"""Private inquiry record and provenance-preserving facts (R02, R11).

Facts are append-only with supersession: a correction creates a new row and
marks the prior one superseded. Current retrieval excludes superseded rows.
Extracted facts carry provenance to the exact conversation turn and quote they
were derived from, and start as candidates until the user confirms them.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin


class Inquiry(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "inquiries"
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    topic: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # The owner's own name for the chat. Shown only to the owner and never sent
    # with a request, so renaming touches no consent, preview or screening.
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    conversation_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    desired_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    memory_epoch: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    deletion_generation: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exclude_from_long_term_memory: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )


class Fact(Base, IdMixin, TimestampMixin):
    """A single confirmed or candidate fact with provenance and supersession.

    origin: user_assertion | extracted | inferred | peer_claim
    confirmation_state: candidate | confirmed | superseded
    Extracted facts record the conversation turn they came from and the exact
    quote, so the user can see WHY a candidate fact was proposed before
    confirming it. A candidate fact is never shareable until confirmed.
    """
    __tablename__ = "facts"
    __table_args__ = (
        # A fact can be superseded at most once: concurrent corrections with the
        # same If-Match cannot both create a "current" successor.
        Index(
            "uq_facts_supersedes_id",
            "supersedes_id",
            unique=True,
            postgresql_where=text("supersedes_id IS NOT NULL"),
        ),
    )
    inquiry_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmation_state: Mapped[str] = mapped_column(String(32), default="candidate", nullable=False)
    # Links the superseding fact back to the one it replaces (same key).
    supersedes_id: Mapped[str] = mapped_column(ForeignKey("facts.id"), nullable=True)
    # Provenance for extracted/inferred facts: the originating turn and the exact
    # quote the model proposed the fact from.
    source_turn_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversation_turns.id"), nullable=True
    )
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Whether a controlled (domain) key was used. Unknown keys are allowed as
    # candidates but recorded as uncontrolled for the UI to flag.
    controlled_key: Mapped[bool] = mapped_column(
        default=True, nullable=False, server_default="true"
    )
    source_pointer: Mapped[str] = mapped_column(String(255), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # normal | retained | deleted
    retention_state: Mapped[str] = mapped_column(
        String(16), default="normal", server_default="normal", nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
