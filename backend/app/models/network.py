"""Authenticated agent-to-agent network: threads, messages, inbox, mandates.
Implements docs/08 sections 2-5. The server resolves the sender from the
authenticated service identity and rejects any mismatch with a body-supplied
sender id. Messages are deduplicated by message_id. Mandates bound what a
personal agent may disclose and to whom.
"""
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

MESSAGE_TYPES = (
    "capability_query", "service_query", "research_request", "review_request",
    "clarification_request", "proposal", "task_update", "result",
    "cancel", "receipt", "error",
)


class AgentMandate(Base, IdMixin, TimestampMixin):
    """A user-approved bounded coordination grant (R13, docs/08 section 5)."""
    __tablename__ = "agent_mandates"
    grantor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    grantee_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=True)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    # The exact question the user confirmed in the preview. The send refuses any
    # payload question that differs from this (the user consented to exactly this
    # question being asked). Empty string means "no bound question" (legacy).
    question: Mapped[str] = mapped_column(Text, default="", nullable=False, server_default="")
    # Comma-separated allowed recipient agent ids and permitted message types.
    allowed_recipient_agent_ids: Mapped[str] = mapped_column(Text, default="", nullable=False)
    allowed_message_types: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Comma-separated fact keys the agent may disclose; everything else excluded.
    shareable_fact_keys: Mapped[str] = mapped_column(Text, default="", nullable=False)
    max_messages: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    # Reserved atomically on each outbound message (UPDATE ... RETURNING).
    messages_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_hop_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_tokens: Mapped[int] = mapped_column(BigInteger, default=200000, nullable=False)
    max_model_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=1000000000, nullable=False)
    # ISO date; None means no expiry. Expired mandates authorise nothing.
    expires_at: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # active | revoked | expired
    state: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    # Set when a confirmed fact this mandate may disclose is corrected AFTER the
    # grant but BEFORE it was used (messages_used == 0). The stricter option: the
    # mandate is blocked until the user re-previews and re-consents to the new
    # value. The send path refuses a mandate needing re-consent.
    needs_reconsent: Mapped[bool] = mapped_column(
        default=False, nullable=False, server_default="false"
    )


class MandatePreview(Base, IdMixin, TimestampMixin):
    """A pre-grant disclosure package the user previews before any mandate is
    granted or message sent (docs/08 section 5; trust-and-implementation:
    "preview returns the disclosure package + hash; grant requires that hash and
    refuses if facts/recipient changed since preview -> 409 stale").

    The preview binds EXACTLY what the user saw: the recipients, the message
    type, the shareable fact keys AND the confirmed values resolved at preview
    time, the matter jurisdiction, and the exact question text to be asked. The
    grant endpoint recomputes the package from live state and compares its hash;
    any drift (a corrected fact value, a recipient that lost verification)
    invalidates the preview and the grant is refused. Only confirmed facts ever
    enter a preview.
    """
    __tablename__ = "mandate_previews"
    __table_args__ = (
        Index(
            "uq_open_preview_hash", "grantor_user_id", "preview_hash", unique=True,
            postgresql_where=text("state = 'open'"),
        ),
    )
    grantor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    grantee_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    # The exact question the user confirmed; part of the hashed package so the
    # send can refuse a payload question that differs from what was previewed.
    question: Mapped[str] = mapped_column(Text, default="", nullable=False, server_default="")
    # The exact scope the user confirmed, stored comma-separated / scalar.
    allowed_recipient_agent_ids: Mapped[str] = mapped_column(Text, default="", nullable=False)
    allowed_message_types: Mapped[str] = mapped_column(Text, default="", nullable=False)
    shareable_fact_keys: Mapped[str] = mapped_column(Text, default="", nullable=False)
    max_messages: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    max_hop_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_tokens: Mapped[int] = mapped_column(BigInteger, default=200000, nullable=False)
    max_model_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, default=1000000000, nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    # The canonical hash over the disclosure package; the grant must present it.
    preview_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # consumed once a mandate is granted from it (single use); stale once a
    # dependent fact value was corrected after the preview was shown.
    state: Mapped[str] = mapped_column(String(16), default="open", nullable=False)


class NetworkThread(Base, IdMixin, TimestampMixin):
    """A correlated conversation between two agent principals."""
    __tablename__ = "network_threads"
    initiator_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=True)
    purpose: Mapped[str] = mapped_column(Text, nullable=True)


class AgentMessage(Base, IdMixin, TimestampMixin):
    """A typed peer message. Deduplicated by (thread, message_id)."""
    __tablename__ = "agent_messages"
    __table_args__ = (
        UniqueConstraint("thread_id", "client_message_id", name="uq_thread_msgid"),
        # Sender-scoped and daily message-admission gap checks.
        Index("ix_agent_messages_sender_agent_id", "sender_agent_id"),
        Index("ix_agent_messages_created_at", "created_at"),
    )
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("network_threads.id"), index=True, nullable=False
    )
    # The sender-supplied logical id; combined with thread for dedup.
    client_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    # Resolved server-side from the authenticated principal — never trusted from body.
    sender_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), nullable=True)
    mandate_id: Mapped[str] = mapped_column(ForeignKey("agent_mandates.id"), nullable=True)
    message_type: Mapped[str] = mapped_column(String(48), nullable=False)
    in_reply_to: Mapped[str] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=True)
    purpose: Mapped[str] = mapped_column(Text, nullable=True)
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # Hash of type+purpose+payload; binds retries and approvals to exact content.
    payload_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # Response provenance (docs/08 section 4): automated_under_policy|human_reviewed|human_authored
    provenance: Mapped[str] = mapped_column(String(32), nullable=True)
    # Non-substantive scope of a professional-authored or approved reply (R24).
    reply_scope: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AgentInboxReceipt(Base, IdMixin, TimestampMixin):
    """Transport/processing receipt, separate from a substantive reply.

    held_for_resume preserves a reply received during a pause; archived_late
    records a reply after stopped work without waking new processing.
    """
    __tablename__ = "agent_inbox_receipts"
    __table_args__ = (UniqueConstraint("message_id", name="uq_receipt_message"),)
    message_id: Mapped[str] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=False
    )
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="received", nullable=False)


class HumanReview(Base, IdMixin, TimestampMixin):
    """A professional review gate bound to exact content (R14, docs/08 section 9).
    Created when a response requires human judgment. A timeout or arbitrary peer
    receipt never approves it; only an explicit decision by the assigned reviewer
    on the exact content hash does.
    """
    __tablename__ = "human_reviews"
    __table_args__ = (
        UniqueConstraint("originating_message_id", name="uq_review_originating_message"),
    )
    # Nullable: a review gate may be opened against a thread/message before a
    # durable task is attached (full flow binds the task when present).
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("durable_tasks.id"), index=True, nullable=True
    )
    message_id: Mapped[str] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=True
    )
    # Exact routing binding (fix for review mis-routing): the thread and the
    # originating request this review answers, plus the configuration version
    # and request content hash it was prepared under.
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("network_threads.id"), index=True, nullable=False
    )
    originating_message_id: Mapped[str] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=False
    )
    originating_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_id: Mapped[str] = mapped_column(
        ForeignKey("agent_configurations.id"), nullable=False
    )
    configuration_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scope_jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scope_category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewer_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # The exact draft text under review; sent verbatim on approval.
    draft_content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recipient_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    # pending | approved | rejected | expired | invalidated
    state: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    # The professional (user) who decided, and the resulting sent message.
    decided_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    sent_message_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=True
    )


class ProfessionalThreadControl(Base, TimestampMixin):
    """Conversation-scoped control, independent of other firms' coordination work."""
    __tablename__ = "professional_thread_controls"
    __table_args__ = (
        CheckConstraint("mode IN ('human', 'agent') AND revision > 0", name="ck_thread_control"),
    )
    thread_id: Mapped[str] = mapped_column(ForeignKey("network_threads.id"), primary_key=True)
    review_id: Mapped[str | None] = mapped_column(ForeignKey("human_reviews.id"), nullable=True)
    controller_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    handoff_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handoff_exchange_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ThreadControlOperation(Base, IdMixin, TimestampMixin):
    """Immutable human intent and its exact committed step/message references."""
    __tablename__ = "thread_control_operations"
    __table_args__ = (
        UniqueConstraint("thread_id", "client_operation_id", name="uq_thread_control_operation"),
        UniqueConstraint("task_id", name="uq_thread_control_task"),
        UniqueConstraint("step_commit_id", name="uq_thread_control_step"),
        CheckConstraint(
            "action IN ('takeover', 'human_reply', 'resume') AND expected_revision >= 0",
            name="ck_control_operation"),
    )
    thread_id: Mapped[str] = mapped_column(ForeignKey("network_threads.id"), nullable=False)
    review_id: Mapped[str | None] = mapped_column(ForeignKey("human_reviews.id"), nullable=True)
    actor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("durable_tasks.id"), nullable=False)
    originating_message_id: Mapped[str] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=False,
    )
    client_operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    exchange_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    input_text: Mapped[str] = mapped_column(Text, nullable=False)
    reply_scope: Mapped[str | None] = mapped_column(String(32), nullable=True)
    intent_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_message_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_messages.id"), nullable=True,
    )
    step_commit_id: Mapped[str | None] = mapped_column(
        ForeignKey("application_step_commits.id"), nullable=True,
    )
