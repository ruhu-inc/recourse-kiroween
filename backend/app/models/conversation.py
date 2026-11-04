"""Persistent matter conversation timeline and derived summary (R11, docs/07
memory lifecycle).

The user's conversation with their personal agent, and the network events the
timeline shows (mandate granted, request sent, reply/waiting/declined), are
persisted against the matter and owner-scoped. Reloading the app resumes the
same matter and renders the same timeline — nothing lives only in React state.

A matter also carries a single DERIVED SUMMARY. It is a projection of confirmed
facts and turns, never an authority of its own; a fact correction marks it stale
in the same transaction so a superseded value can never survive in a summary
(trust-and-implementation: derived summaries must not revive superseded facts).
"""
from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

# Turn roles and event kinds the timeline renders.
ROLE_USER = "user"
ROLE_AGENT = "agent"
ROLE_SYSTEM = "system"
ROLE_EVENT = "event"


class ConversationTurn(Base, IdMixin, TimestampMixin):
    """One entry in a matter's persistent timeline.

    role: user | agent | system | event
    For `event` turns, `kind` names the network event (mandate_granted,
    request_sent, reply, waiting, declined, failed) and `data` carries its
    structured detail (provenance, responding agent/owner names) as JSON. Plain
    conversation turns (user/agent/system) leave kind/data empty.
    Ordering is by (created_at, seq) so same-millisecond turns keep their order.
    """
    __tablename__ = "conversation_turns"
    inquiry_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False
    )
    # Denormalised owner for cheap owner-scoped reads; always equals the matter's
    # owner (set server-side, never from the client).
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Event subtype for role == "event"; empty for plain turns.
    kind: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    # Structured event detail as JSON (provenance, names). Empty object default.
    data: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # Monotonic per-matter sequence to make ordering stable and deterministic.
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class MatterSummary(Base, IdMixin, TimestampMixin):
    """A single derived summary per matter. Stale once any dependent confirmed
    fact is corrected; regenerated on demand, never trusted while stale."""
    __tablename__ = "matter_summaries"
    __table_args__ = (UniqueConstraint("inquiry_id", name="uq_summary_inquiry"),)
    inquiry_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), index=True, nullable=False
    )
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # True once invalidated by a correction; a stale summary is not shown as
    # current and must be regenerated before reuse.
    stale: Mapped[bool] = mapped_column(default=False, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
