"""Billing data models and state machines (billing Groups 1-9).

Invariants enforced at the schema level:
- All money is stored as integer minor units (BigInteger) in one ISO-4217 currency
  per quote/invoice. Floating-point types are never used.
- No card numbers, bank login credentials, or payment secrets have columns here.
- Quote revisions, approvals, acceptances, invoice events, payment records,
  refund records, and timeline events are append-only.
- Invoice numbers are unique and sequential per Payee principal without gaps
  from failed transactions (via PayeeInvoiceCounter locked in-transaction).
- At most one QuoteAcceptance per quote/revision, at most one active (non-void)
  Invoice per acceptance, and at most one PaymentRecord per invoice.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin, _now

# --- Quote lifecycle ---

QUOTE_DRAFT = "draft"
QUOTE_AWAITING_APPROVAL = "awaiting_approval"
QUOTE_APPROVED = "approved"
QUOTE_SENT = "sent"
QUOTE_ACCEPTED = "accepted"
QUOTE_DECLINED = "declined"
QUOTE_EXPIRED = "expired"
QUOTE_WITHDRAWN = "withdrawn"
QUOTE_REJECTED = "rejected"

QUOTE_STATES = (
    QUOTE_DRAFT,
    QUOTE_AWAITING_APPROVAL,
    QUOTE_APPROVED,
    QUOTE_SENT,
    QUOTE_ACCEPTED,
    QUOTE_DECLINED,
    QUOTE_EXPIRED,
    QUOTE_WITHDRAWN,
    QUOTE_REJECTED,
)

TERMINAL_QUOTE_STATES = frozenset({QUOTE_ACCEPTED, QUOTE_DECLINED, QUOTE_EXPIRED, QUOTE_WITHDRAWN})

QUOTE_TRANSITIONS: dict[str, frozenset[str]] = {
    QUOTE_DRAFT: frozenset(
        {
            QUOTE_AWAITING_APPROVAL,
            QUOTE_APPROVED,
            QUOTE_REJECTED,
            QUOTE_WITHDRAWN,
            QUOTE_EXPIRED,
        }
    ),
    QUOTE_AWAITING_APPROVAL: frozenset(
        {
            QUOTE_DRAFT,
            QUOTE_APPROVED,
            QUOTE_REJECTED,
            QUOTE_WITHDRAWN,
            QUOTE_EXPIRED,
        }
    ),
    QUOTE_APPROVED: frozenset(
        {
            QUOTE_SENT,
            QUOTE_DRAFT,
            QUOTE_WITHDRAWN,
            QUOTE_EXPIRED,
        }
    ),
    QUOTE_SENT: frozenset(
        {
            QUOTE_ACCEPTED,
            QUOTE_DECLINED,
            QUOTE_EXPIRED,
            QUOTE_WITHDRAWN,
            QUOTE_DRAFT,
        }
    ),
    QUOTE_REJECTED: frozenset({QUOTE_DRAFT, QUOTE_WITHDRAWN}),
    QUOTE_ACCEPTED: frozenset(),
    QUOTE_DECLINED: frozenset(),
    QUOTE_EXPIRED: frozenset(),
    QUOTE_WITHDRAWN: frozenset(),
}

# --- Invoice lifecycle ---

INVOICE_ISSUED = "issued"
INVOICE_PAID = "paid"
INVOICE_VOID = "void"
INVOICE_PARTLY_REFUNDED = "partly_refunded"
INVOICE_REFUNDED = "refunded"

INVOICE_STATES = (
    INVOICE_ISSUED,
    INVOICE_PAID,
    INVOICE_VOID,
    INVOICE_PARTLY_REFUNDED,
    INVOICE_REFUNDED,
)

TERMINAL_INVOICE_STATES = frozenset({INVOICE_VOID, INVOICE_REFUNDED})

INVOICE_TRANSITIONS: dict[str, frozenset[str]] = {
    INVOICE_ISSUED: frozenset({INVOICE_PAID, INVOICE_VOID}),
    INVOICE_PAID: frozenset({INVOICE_PARTLY_REFUNDED, INVOICE_REFUNDED}),
    INVOICE_PARTLY_REFUNDED: frozenset({INVOICE_PARTLY_REFUNDED, INVOICE_REFUNDED}),
    INVOICE_REFUNDED: frozenset(),
    INVOICE_VOID: frozenset(),
}

WORK_HOLD_HELD = "held"
WORK_HOLD_RELEASED = "released"
WORK_HOLD_EXPIRED = "expired"
WORK_HOLD_STOPPED = "stopped"

WORK_HOLD_STATES = (WORK_HOLD_HELD, WORK_HOLD_RELEASED, WORK_HOLD_EXPIRED, WORK_HOLD_STOPPED)

DELIVERY_NOT_DELIVERED = "not_delivered"
DELIVERY_PARTLY_DELIVERED = "partly_delivered"
DELIVERY_DELIVERED = "delivered"

DELIVERY_STATES = (DELIVERY_NOT_DELIVERED, DELIVERY_PARTLY_DELIVERED, DELIVERY_DELIVERED)

DISPUTE_OPEN = "open"
DISPUTE_ACKNOWLEDGED = "acknowledged"
DISPUTE_RESOLVED = "resolved"
DISPUTE_CLOSED = "closed"

DISPUTE_STATES = (DISPUTE_OPEN, DISPUTE_ACKNOWLEDGED, DISPUTE_RESOLVED, DISPUTE_CLOSED)

PAYMENT_STEP_MANUAL = "manual"
PAYMENT_STEP_PROVIDER = "provider"


class BillingSettings(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Per-agent billing configuration. Billing stays off until enabled by the professional."""

    __tablename__ = "billing_settings"
    __table_args__ = (
        CheckConstraint(
            "payment_step IN ('manual', 'provider')", name="ck_billing_settings_payment_step"
        ),
        CheckConstraint(
            "default_due_days >= 1 AND default_due_days <= 365",
            name="ck_billing_settings_due_days",
        ),
        CheckConstraint(
            "max_payment_reminders >= 0 AND max_payment_reminders <= 10",
            name="ck_billing_settings_reminders",
        ),
    )

    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), unique=True, nullable=False
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    payment_step: Mapped[str] = mapped_column(
        String(32), default=PAYMENT_STEP_MANUAL, server_default=PAYMENT_STEP_MANUAL, nullable=False
    )
    payment_instructions: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    terms_version: Mapped[str] = mapped_column(
        String(64), default="v1", server_default="v1", nullable=False
    )
    default_terms: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    default_cancellation_terms: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    default_due_days: Mapped[int] = mapped_column(
        Integer, default=14, server_default="14", nullable=False
    )
    max_payment_reminders: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    updated_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class PayeeInvoiceCounter(Base):
    """Row-locked per-Payee invoice sequence generator to prevent gaps on rollback."""

    __tablename__ = "billing_invoice_counters"
    __table_args__ = (
        CheckConstraint("next_sequence >= 1", name="ck_billing_counter_positive"),
    )

    payee_principal_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    next_sequence: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now,
        server_default=func.now(), nullable=False,
    )


class Quote(Base, IdMixin, TimestampMixin):
    """Fixed-price quote offered by a professional to one client on one matter."""

    __tablename__ = "billing_quotes"
    __table_args__ = (
        UniqueConstraint("payee_agent_id", "operation_id", name="uq_billing_quote_create_op"),
        Index("ix_billing_quotes_matter_payee", "matter_id", "payee_agent_id"),
        CheckConstraint(
            "status IN ('draft','awaiting_approval','approved','sent','accepted',"
            "'declined','expired','withdrawn','rejected')",
            name="ck_billing_quotes_status",
        ),
        CheckConstraint("current_revision >= 1", name="ck_billing_quotes_revision"),
        CheckConstraint("reminder_count >= 0", name="ck_billing_quotes_reminders"),
    )

    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    client_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    payee_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), index=True, nullable=False
    )
    payee_principal_key: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    payee_display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    payee_handle: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    follows_quote_id: Mapped[str | None] = mapped_column(
        ForeignKey("billing_quotes.id"), nullable=True
    )
    current_revision: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    current_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=QUOTE_DRAFT, server_default=QUOTE_DRAFT, nullable=False
    )
    approved_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    drafted_by_agent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reminder_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )


class QuoteRevision(Base, IdMixin):
    """Immutable snapshot of one quote revision and its canonical SHA-256 hash."""

    __tablename__ = "billing_quote_revisions"
    __table_args__ = (
        UniqueConstraint("quote_id", "revision", name="uq_billing_quote_revision"),
        UniqueConstraint("quote_id", "operation_id", name="uq_billing_quote_revision_op"),
        CheckConstraint("revision >= 1", name="ck_billing_quote_rev_num"),
        CheckConstraint("total_minor > 0", name="ck_billing_quote_rev_total_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_quote_rev_currency"),
        CheckConstraint(
            "payment_due_days >= 1 AND payment_due_days <= 365",
            name="ck_billing_quote_rev_due_days",
        ),
        CheckConstraint(
            "internal_estimate_minor IS NULL OR internal_estimate_minor >= 0",
            name="ck_billing_quote_rev_estimate_nonneg",
        ),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    quote_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quotes.id"), index=True, nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    quoted_work_title: Mapped[str] = mapped_column(String(255), nullable=False)
    quoted_work_description: Mapped[str] = mapped_column(Text, nullable=False)
    inclusions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    exclusions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    total_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    tax_lines: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    terms: Mapped[str] = mapped_column(Text, nullable=False)
    terms_version: Mapped[str] = mapped_column(
        String(64), default="v1", server_default="v1", nullable=False
    )
    cancellation_terms: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    payment_due_days: Mapped[int] = mapped_column(
        Integer, default=14, server_default="14", nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    work_plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    work_plan_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uses_legal_agents: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    # Firm-private estimate; never shown to clients or included in client views.
    internal_estimate_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    drafted_by_agent: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    drafted_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class QuoteApproval(Base, IdMixin):
    """Append-only lawyer approval or rejection bound to an exact quote revision and hash."""

    __tablename__ = "billing_quote_approvals"
    __table_args__ = (
        UniqueConstraint("quote_id", "operation_id", name="uq_billing_quote_approval_op"),
        Index(
            "uq_billing_quote_revision_approved",
            "quote_revision_id",
            unique=True,
            postgresql_where=text("decision = 'approved'"),
        ),
        CheckConstraint(
            "decision IN ('approved', 'rejected')", name="ck_billing_approval_decision"
        ),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    quote_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quotes.id"), index=True, nullable=False
    )
    quote_revision_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quote_revisions.id"), index=True, nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approver_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class QuoteAcceptance(Base, IdMixin):
    """Append-only client consent to one exact quote revision and hash."""

    __tablename__ = "billing_quote_acceptances"
    __table_args__ = (
        UniqueConstraint("quote_id", name="uq_billing_quote_single_acceptance"),
        UniqueConstraint("quote_revision_id", name="uq_billing_quote_rev_single_acceptance"),
        UniqueConstraint("quote_id", "operation_id", name="uq_billing_quote_acceptance_op"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    quote_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quotes.id"), index=True, nullable=False
    )
    quote_revision_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quote_revisions.id"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    client_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class Invoice(Base, IdMixin, TimestampMixin):
    """Immutable invoice record issued atomically when a quote is accepted."""

    __tablename__ = "billing_invoices"
    __table_args__ = (
        UniqueConstraint(
            "payee_principal_key", "invoice_number", name="uq_billing_invoice_payee_number"
        ),
        UniqueConstraint(
            "payee_principal_key", "sequence_number", name="uq_billing_invoice_payee_seq"
        ),
        Index(
            "uq_billing_invoice_active_acceptance",
            "acceptance_id",
            unique=True,
            postgresql_where=text("status <> 'void'"),
        ),
        Index("ix_billing_invoices_status_due", "status", "due_at"),
        CheckConstraint(
            "status IN ('issued','paid','void','partly_refunded','refunded')",
            name="ck_billing_invoices_status",
        ),
        CheckConstraint("sequence_number >= 1", name="ck_billing_invoices_seq_positive"),
        CheckConstraint("total_minor > 0", name="ck_billing_invoices_total_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_invoices_currency"),
        CheckConstraint("platform_fee_minor = 0", name="ck_billing_invoices_zero_platform_fee"),
        CheckConstraint(
            "refunded_total_minor >= 0 AND refunded_total_minor <= total_minor",
            name="ck_billing_invoices_refunded_bounds",
        ),
        CheckConstraint(
            "work_hold_state IN ('held','released','expired','stopped')",
            name="ck_billing_invoices_hold_state",
        ),
        CheckConstraint(
            "delivery_state IN ('not_delivered','partly_delivered','delivered')",
            name="ck_billing_invoices_delivery_state",
        ),
    )

    payee_principal_key: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False)
    quote_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quotes.id"), index=True, nullable=False
    )
    quote_revision_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quote_revisions.id"), nullable=False
    )
    quote_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    acceptance_id: Mapped[str] = mapped_column(
        ForeignKey("billing_quote_acceptances.id"), index=True, nullable=False
    )
    supersedes_invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("billing_invoices.id"), nullable=True
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    payer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    payer_display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    payee_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), index=True, nullable=False
    )
    payee_display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    payee_handle: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    quoted_work_title: Mapped[str] = mapped_column(String(255), nullable=False)
    quoted_work_summary: Mapped[str] = mapped_column(Text, nullable=False)
    total_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    tax_lines: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    platform_fee_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    payment_step: Mapped[str] = mapped_column(
        String(32), default=PAYMENT_STEP_MANUAL, server_default=PAYMENT_STEP_MANUAL, nullable=False
    )
    payment_instructions: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default=INVOICE_ISSUED, server_default=INVOICE_ISSUED, nullable=False
    )
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    refunded_total_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    work_hold_state: Mapped[str] = mapped_column(
        String(24), default=WORK_HOLD_HELD, server_default=WORK_HOLD_HELD, nullable=False
    )
    work_released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivery_state: Mapped[str] = mapped_column(
        String(24),
        default=DELIVERY_NOT_DELIVERED,
        server_default=DELIVERY_NOT_DELIVERED,
        nullable=False,
    )
    delivery_receipt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    undelivered_notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class InvoiceEvent(Base, IdMixin):
    """Append-only state transition and audit log for an invoice."""

    __tablename__ = "billing_invoice_events"
    __table_args__ = (
        Index("ix_billing_invoice_events_invoice_at", "invoice_id", "created_at"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("billing_invoices.id"), index=True, nullable=False
    )
    event_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )


class PaymentRecord(Base, IdMixin):
    """Append-only record that an invoice was paid. Strictly one per invoice."""

    __tablename__ = "billing_payment_records"
    __table_args__ = (
        UniqueConstraint("invoice_id", name="uq_billing_payment_single_invoice"),
        UniqueConstraint("invoice_id", "operation_id", name="uq_billing_payment_op"),
        CheckConstraint("payment_step IN ('manual', 'provider')", name="ck_billing_payment_step"),
        CheckConstraint("amount_minor > 0", name="ck_billing_payment_amount_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_payment_currency"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("billing_invoices.id"), index=True, nullable=False
    )
    payment_step: Mapped[str] = mapped_column(
        String(32), default=PAYMENT_STEP_MANUAL, server_default=PAYMENT_STEP_MANUAL, nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    payment_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    recorded_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    provider_payment_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class RefundRecord(Base, IdMixin):
    """Append-only record that some or all of a paid invoice was refunded."""

    __tablename__ = "billing_refund_records"
    __table_args__ = (
        UniqueConstraint("invoice_id", "operation_id", name="uq_billing_refund_op"),
        CheckConstraint("amount_minor > 0", name="ck_billing_refund_amount_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_refund_currency"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("billing_invoices.id"), index=True, nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    reason_code: Mapped[str] = mapped_column(
        String(48), default="payee_decision", server_default="payee_decision", nullable=False
    )
    refund_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    recorded_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class BillingDispute(Base, IdMixin, TimestampMixin):
    """Client-raised billing dispute recorded on an invoice; platform records and never decides."""

    __tablename__ = "billing_disputes"
    __table_args__ = (
        UniqueConstraint("invoice_id", "operation_id", name="uq_billing_dispute_op"),
        CheckConstraint(
            "status IN ('open','acknowledged','resolved','closed')",
            name="ck_billing_disputes_status",
        ),
    )

    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("billing_invoices.id"), index=True, nullable=False
    )
    opened_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default=DISPUTE_OPEN, server_default=DISPUTE_OPEN, nullable=False
    )
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class BillingTimelineEvent(Base, IdMixin):
    """Append-only content-free billing timeline event written in the same transaction."""

    __tablename__ = "billing_timeline_events"
    __table_args__ = (
        Index("ix_billing_timeline_matter_at", "matter_id", "created_at"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    quote_id: Mapped[str | None] = mapped_column(ForeignKey("billing_quotes.id"), nullable=True)
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("billing_invoices.id"), nullable=True)
    event_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    plain_label: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class BillingOperationKey(Base, IdMixin):
    """Idempotency ledger for billing mutations keyed by (scope, target_id, operation_id)."""

    __tablename__ = "billing_operation_keys"
    __table_args__ = (
        UniqueConstraint("scope", "target_id", "operation_id", name="uq_billing_op_key"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, server_default=func.now(), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(48), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
