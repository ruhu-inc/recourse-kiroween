"""Private inquiry record and provenance-preserving facts (R02, R11).

Facts are append-only with supersession: a correction creates a new row and
marks the prior one superseded. Current retrieval excludes superseded rows.
"""
from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin


class Inquiry(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "inquiries"

    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=True)
    topic: Mapped[str] = mapped_column(String(128), nullable=True)
    conversation_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    desired_outcome: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)


class Fact(Base, IdMixin, TimestampMixin):
    """A single confirmed or candidate fact with provenance and supersession.

    origin: user_assertion | extracted | inferred | peer_claim
    confirmation_state: candidate | confirmed | superseded
    """
    __tablename__ = "facts"

    inquiry_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmation_state: Mapped[str] = mapped_column(String(32), default="candidate", nullable=False)
    # Links the superseding fact back to the one it replaces (same key).
    supersedes_id: Mapped[str] = mapped_column(ForeignKey("facts.id"), nullable=True)
    source_pointer: Mapped[str] = mapped_column(String(255), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
