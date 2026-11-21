"""billing quotes, approvals, acceptances, invoices, payments, refunds and disputes

Revision ID: b8e4c1a7f302
Revises: e8a2c4f1b703
Create Date: 2026-11-21 04:52:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8e4c1a7f302"
down_revision: str | Sequence[str] | None = "e8a2c4f1b703"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create billing tables with integer minor-unit money constraints and append-only records."""
    op.create_table(
        "billing_settings",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("agent_id", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("payment_step", sa.String(length=32), server_default="manual", nullable=False),
        sa.Column("payment_instructions", sa.Text(), server_default="", nullable=False),
        sa.Column("terms_version", sa.String(length=64), server_default="v1", nullable=False),
        sa.Column("default_terms", sa.Text(), server_default="", nullable=False),
        sa.Column("default_cancellation_terms", sa.Text(), server_default="", nullable=False),
        sa.Column("default_due_days", sa.Integer(), server_default="14", nullable=False),
        sa.Column("max_payment_reminders", sa.Integer(), server_default="3", nullable=False),
        sa.Column("updated_by_user_id", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "payment_step IN ('manual', 'provider')", name="ck_billing_settings_payment_step"
        ),
        sa.CheckConstraint(
            "default_due_days >= 1 AND default_due_days <= 365",
            name="ck_billing_settings_due_days",
        ),
        sa.CheckConstraint(
            "max_payment_reminders >= 0 AND max_payment_reminders <= 10",
            name="ck_billing_settings_reminders",
        ),
        sa.ForeignKeyConstraint(["agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_id"),
    )

    op.create_table(
        "billing_invoice_counters",
        sa.Column("payee_principal_key", sa.String(length=96), nullable=False),
        sa.Column("next_sequence", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("next_sequence >= 1", name="ck_billing_counter_positive"),
        sa.PrimaryKeyConstraint("payee_principal_key"),
    )

    op.create_table(
        "billing_quotes",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("client_user_id", sa.String(length=32), nullable=False),
        sa.Column("payee_agent_id", sa.String(length=32), nullable=False),
        sa.Column("payee_principal_key", sa.String(length=96), nullable=False),
        sa.Column("payee_display_name", sa.String(length=255), nullable=False),
        sa.Column("payee_handle", sa.String(length=64), server_default="", nullable=False),
        sa.Column("follows_quote_id", sa.String(length=32), nullable=True),
        sa.Column("current_revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("current_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="draft", nullable=False),
        sa.Column("approved_revision", sa.Integer(), nullable=True),
        sa.Column("approved_hash", sa.String(length=64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_revision", sa.Integer(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("declined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("drafted_by_agent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.Column("reminder_count", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "status IN ('draft','awaiting_approval','approved','sent','accepted',"
            "'declined','expired','withdrawn','rejected')",
            name="ck_billing_quotes_status",
        ),
        sa.CheckConstraint("current_revision >= 1", name="ck_billing_quotes_revision"),
        sa.CheckConstraint("reminder_count >= 0", name="ck_billing_quotes_reminders"),
        sa.ForeignKeyConstraint(["client_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["follows_quote_id"], ["billing_quotes.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["payee_agent_id"], ["agent_identities.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("payee_agent_id", "operation_id", name="uq_billing_quote_create_op"),
    )
    op.create_index("ix_billing_quotes_matter_id", "billing_quotes", ["matter_id"])
    op.create_index("ix_billing_quotes_client_user_id", "billing_quotes", ["client_user_id"])
    op.create_index("ix_billing_quotes_payee_agent_id", "billing_quotes", ["payee_agent_id"])
    op.create_index(
        "ix_billing_quotes_payee_principal_key", "billing_quotes", ["payee_principal_key"]
    )
    op.create_index(
        "ix_billing_quotes_matter_payee", "billing_quotes", ["matter_id", "payee_agent_id"]
    )

    op.create_table(
        "billing_quote_revisions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("quote_id", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("quote_hash", sa.String(length=64), nullable=False),
        sa.Column("quoted_work_title", sa.String(length=255), nullable=False),
        sa.Column("quoted_work_description", sa.Text(), nullable=False),
        sa.Column(
            "inclusions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "exclusions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "tax_lines",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("terms", sa.Text(), nullable=False),
        sa.Column("terms_version", sa.String(length=64), server_default="v1", nullable=False),
        sa.Column("cancellation_terms", sa.Text(), server_default="", nullable=False),
        sa.Column("payment_due_days", sa.Integer(), server_default="14", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("work_plan_id", sa.String(length=64), nullable=True),
        sa.Column("work_plan_revision", sa.Integer(), nullable=True),
        sa.Column("uses_legal_agents", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("internal_estimate_minor", sa.BigInteger(), nullable=True),
        sa.Column("drafted_by_agent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("drafted_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("revision >= 1", name="ck_billing_quote_rev_num"),
        sa.CheckConstraint("total_minor > 0", name="ck_billing_quote_rev_total_positive"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_quote_rev_currency"),
        sa.CheckConstraint(
            "payment_due_days >= 1 AND payment_due_days <= 365",
            name="ck_billing_quote_rev_due_days",
        ),
        sa.CheckConstraint(
            "internal_estimate_minor IS NULL OR internal_estimate_minor >= 0",
            name="ck_billing_quote_rev_estimate_nonneg",
        ),
        sa.ForeignKeyConstraint(["drafted_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("quote_id", "revision", name="uq_billing_quote_revision"),
        sa.UniqueConstraint("quote_id", "operation_id", name="uq_billing_quote_revision_op"),
    )
    op.create_index("ix_billing_quote_revisions_quote_id", "billing_quote_revisions", ["quote_id"])

    op.create_table(
        "billing_quote_approvals",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("quote_id", sa.String(length=32), nullable=False),
        sa.Column("quote_revision_id", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("quote_hash", sa.String(length=64), nullable=False),
        sa.Column("approver_user_id", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected')", name="ck_billing_approval_decision"
        ),
        sa.ForeignKeyConstraint(["approver_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.ForeignKeyConstraint(["quote_revision_id"], ["billing_quote_revisions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("quote_id", "operation_id", name="uq_billing_quote_approval_op"),
    )
    op.create_index("ix_billing_quote_approvals_quote_id", "billing_quote_approvals", ["quote_id"])
    op.create_index(
        "ix_billing_quote_approvals_quote_revision_id",
        "billing_quote_approvals",
        ["quote_revision_id"],
    )
    op.create_index(
        "uq_billing_quote_revision_approved",
        "billing_quote_approvals",
        ["quote_revision_id"],
        unique=True,
        postgresql_where=sa.text("decision = 'approved'"),
    )

    op.create_table(
        "billing_quote_acceptances",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("quote_id", sa.String(length=32), nullable=False),
        sa.Column("quote_revision_id", sa.String(length=32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("quote_hash", sa.String(length=64), nullable=False),
        sa.Column("client_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["client_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.ForeignKeyConstraint(["quote_revision_id"], ["billing_quote_revisions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("quote_id", name="uq_billing_quote_single_acceptance"),
        sa.UniqueConstraint("quote_revision_id", name="uq_billing_quote_rev_single_acceptance"),
        sa.UniqueConstraint("quote_id", "operation_id", name="uq_billing_quote_acceptance_op"),
    )
    op.create_index(
        "ix_billing_quote_acceptances_quote_id", "billing_quote_acceptances", ["quote_id"]
    )
    op.create_index(
        "ix_billing_quote_acceptances_client_user_id",
        "billing_quote_acceptances",
        ["client_user_id"],
    )
    op.create_index(
        "ix_billing_quote_acceptances_matter_id", "billing_quote_acceptances", ["matter_id"]
    )

    op.create_table(
        "billing_invoices",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("payee_principal_key", sa.String(length=96), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("invoice_number", sa.String(length=64), nullable=False),
        sa.Column("quote_id", sa.String(length=32), nullable=False),
        sa.Column("quote_revision_id", sa.String(length=32), nullable=False),
        sa.Column("quote_revision", sa.Integer(), nullable=False),
        sa.Column("quote_hash", sa.String(length=64), nullable=False),
        sa.Column("acceptance_id", sa.String(length=32), nullable=False),
        sa.Column("supersedes_invoice_id", sa.String(length=32), nullable=True),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("payer_user_id", sa.String(length=32), nullable=False),
        sa.Column("payer_display_name", sa.String(length=255), nullable=False),
        sa.Column("payee_agent_id", sa.String(length=32), nullable=False),
        sa.Column("payee_display_name", sa.String(length=255), nullable=False),
        sa.Column("payee_handle", sa.String(length=64), server_default="", nullable=False),
        sa.Column("quoted_work_title", sa.String(length=255), nullable=False),
        sa.Column("quoted_work_summary", sa.Text(), nullable=False),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "tax_lines",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("platform_fee_minor", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("payment_step", sa.String(length=32), server_default="manual", nullable=False),
        sa.Column("payment_instructions", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="issued", nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.Column("refunded_total_minor", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("work_hold_state", sa.String(length=24), server_default="held", nullable=False),
        sa.Column("work_released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "delivery_state",
            sa.String(length=24),
            server_default="not_delivered",
            nullable=False,
        ),
        sa.Column("delivery_receipt_id", sa.String(length=64), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undelivered_notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('issued','paid','void','partly_refunded','refunded')",
            name="ck_billing_invoices_status",
        ),
        sa.CheckConstraint("sequence_number >= 1", name="ck_billing_invoices_seq_positive"),
        sa.CheckConstraint("total_minor > 0", name="ck_billing_invoices_total_positive"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_invoices_currency"),
        sa.CheckConstraint("platform_fee_minor = 0", name="ck_billing_invoices_zero_platform_fee"),
        sa.CheckConstraint(
            "refunded_total_minor >= 0 AND refunded_total_minor <= total_minor",
            name="ck_billing_invoices_refunded_bounds",
        ),
        sa.CheckConstraint(
            "work_hold_state IN ('held','released','expired','stopped')",
            name="ck_billing_invoices_hold_state",
        ),
        sa.CheckConstraint(
            "delivery_state IN ('not_delivered','partly_delivered','delivered')",
            name="ck_billing_invoices_delivery_state",
        ),
        sa.ForeignKeyConstraint(["acceptance_id"], ["billing_quote_acceptances.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["payee_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["payer_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.ForeignKeyConstraint(["quote_revision_id"], ["billing_quote_revisions.id"]),
        sa.ForeignKeyConstraint(["supersedes_invoice_id"], ["billing_invoices.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "payee_principal_key", "invoice_number", name="uq_billing_invoice_payee_number"
        ),
        sa.UniqueConstraint(
            "payee_principal_key", "sequence_number", name="uq_billing_invoice_payee_seq"
        ),
    )
    op.create_index(
        "ix_billing_invoices_payee_principal_key", "billing_invoices", ["payee_principal_key"]
    )
    op.create_index("ix_billing_invoices_quote_id", "billing_invoices", ["quote_id"])
    op.create_index("ix_billing_invoices_acceptance_id", "billing_invoices", ["acceptance_id"])
    op.create_index("ix_billing_invoices_matter_id", "billing_invoices", ["matter_id"])
    op.create_index("ix_billing_invoices_payer_user_id", "billing_invoices", ["payer_user_id"])
    op.create_index("ix_billing_invoices_payee_agent_id", "billing_invoices", ["payee_agent_id"])
    op.create_index("ix_billing_invoices_status_due", "billing_invoices", ["status", "due_at"])
    op.create_index(
        "uq_billing_invoice_active_acceptance",
        "billing_invoices",
        ["acceptance_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'void'"),
    )

    op.create_table(
        "billing_invoice_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("invoice_id", sa.String(length=32), nullable=False),
        sa.Column("event_kind", sa.String(length=48), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=True),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_invoice_events_invoice_id", "billing_invoice_events", ["invoice_id"])
    op.create_index(
        "ix_billing_invoice_events_invoice_at",
        "billing_invoice_events",
        ["invoice_id", "created_at"],
    )

    op.create_table(
        "billing_payment_records",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("invoice_id", sa.String(length=32), nullable=False),
        sa.Column("payment_step", sa.String(length=32), server_default="manual", nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("payment_reference", sa.String(length=128), nullable=False),
        sa.Column("recorded_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider_payment_id", sa.String(length=128), nullable=True),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("payment_step IN ('manual', 'provider')", name="ck_billing_payment_step"),
        sa.CheckConstraint("amount_minor > 0", name="ck_billing_payment_amount_positive"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_payment_currency"),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_id", name="uq_billing_payment_single_invoice"),
        sa.UniqueConstraint("invoice_id", "operation_id", name="uq_billing_payment_op"),
    )
    op.create_index(
        "ix_billing_payment_records_invoice_id", "billing_payment_records", ["invoice_id"]
    )

    op.create_table(
        "billing_refund_records",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("invoice_id", sa.String(length=32), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "reason_code", sa.String(length=48), server_default="payee_decision", nullable=False
        ),
        sa.Column("refund_reference", sa.String(length=128), nullable=False),
        sa.Column("recorded_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_billing_refund_amount_positive"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_billing_refund_currency"),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_id", "operation_id", name="uq_billing_refund_op"),
    )
    op.create_index(
        "ix_billing_refund_records_invoice_id", "billing_refund_records", ["invoice_id"]
    )

    op.create_table(
        "billing_disputes",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("invoice_id", sa.String(length=32), nullable=False),
        sa.Column("opened_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="open", nullable=False),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "status IN ('open','acknowledged','resolved','closed')",
            name="ck_billing_disputes_status",
        ),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.ForeignKeyConstraint(["opened_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_id", "operation_id", name="uq_billing_dispute_op"),
    )
    op.create_index("ix_billing_disputes_invoice_id", "billing_disputes", ["invoice_id"])

    op.create_table(
        "billing_timeline_events",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("quote_id", sa.String(length=32), nullable=True),
        sa.Column("invoice_id", sa.String(length=32), nullable=True),
        sa.Column("event_kind", sa.String(length=48), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("plain_label", sa.String(length=255), nullable=False),
        sa.Column("actor_user_id", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_billing_timeline_events_matter_id", "billing_timeline_events", ["matter_id"]
    )
    op.create_index(
        "ix_billing_timeline_matter_at", "billing_timeline_events", ["matter_id", "created_at"]
    )

    op.create_table(
        "billing_operation_keys",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("scope", sa.String(length=48), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("operation_id", sa.String(length=128), nullable=False),
        sa.Column("operation_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "target_id", "operation_id", name="uq_billing_op_key"),
    )


def downgrade() -> None:
    """Drop billing tables in reverse dependency order."""
    op.drop_table("billing_operation_keys")
    op.drop_index("ix_billing_timeline_matter_at", table_name="billing_timeline_events")
    op.drop_index("ix_billing_timeline_events_matter_id", table_name="billing_timeline_events")
    op.drop_table("billing_timeline_events")
    op.drop_index("ix_billing_disputes_invoice_id", table_name="billing_disputes")
    op.drop_table("billing_disputes")
    op.drop_index("ix_billing_refund_records_invoice_id", table_name="billing_refund_records")
    op.drop_table("billing_refund_records")
    op.drop_index("ix_billing_payment_records_invoice_id", table_name="billing_payment_records")
    op.drop_table("billing_payment_records")
    op.drop_index("ix_billing_invoice_events_invoice_at", table_name="billing_invoice_events")
    op.drop_index("ix_billing_invoice_events_invoice_id", table_name="billing_invoice_events")
    op.drop_table("billing_invoice_events")
    op.drop_index("uq_billing_invoice_active_acceptance", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_status_due", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_payee_agent_id", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_payer_user_id", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_matter_id", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_acceptance_id", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_quote_id", table_name="billing_invoices")
    op.drop_index("ix_billing_invoices_payee_principal_key", table_name="billing_invoices")
    op.drop_table("billing_invoices")
    op.drop_index("ix_billing_quote_acceptances_matter_id", table_name="billing_quote_acceptances")
    op.drop_index(
        "ix_billing_quote_acceptances_client_user_id", table_name="billing_quote_acceptances"
    )
    op.drop_index("ix_billing_quote_acceptances_quote_id", table_name="billing_quote_acceptances")
    op.drop_table("billing_quote_acceptances")
    op.drop_index("uq_billing_quote_revision_approved", table_name="billing_quote_approvals")
    op.drop_index(
        "ix_billing_quote_approvals_quote_revision_id", table_name="billing_quote_approvals"
    )
    op.drop_index("ix_billing_quote_approvals_quote_id", table_name="billing_quote_approvals")
    op.drop_table("billing_quote_approvals")
    op.drop_index("ix_billing_quote_revisions_quote_id", table_name="billing_quote_revisions")
    op.drop_table("billing_quote_revisions")
    op.drop_index("ix_billing_quotes_matter_payee", table_name="billing_quotes")
    op.drop_index("ix_billing_quotes_payee_principal_key", table_name="billing_quotes")
    op.drop_index("ix_billing_quotes_payee_agent_id", table_name="billing_quotes")
    op.drop_index("ix_billing_quotes_client_user_id", table_name="billing_quotes")
    op.drop_index("ix_billing_quotes_matter_id", table_name="billing_quotes")
    op.drop_table("billing_quotes")
    op.drop_table("billing_invoice_counters")
    op.drop_table("billing_settings")
