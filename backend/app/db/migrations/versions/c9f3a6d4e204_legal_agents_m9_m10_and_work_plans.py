"""legal agents M9 bulk review, open-web research, M10 negotiation/filing, and work plans

Revision ID: c9f3a6d4e204
Revises: b8e4c1a7f302
Create Date: 2026-11-21 05:35:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c9f3a6d4e204"
down_revision: str | Sequence[str] | None = "b8e4c1a7f302"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create work plan, M9 bulk review & web research, and M10 negotiation & filing tables."""
    op.create_table(
        "legal_work_plans",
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
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("profile_id", sa.String(length=32), nullable=False),
        sa.Column("professional_agent_id", sa.String(length=32), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("jurisdiction", sa.String(length=64), nullable=False),
        sa.Column("represented_party", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column(
            "cost_label",
            sa.String(length=32),
            server_default="firm_internal_cost",
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=3), server_default="USD", nullable=False),
        sa.Column("estimated_cost_minor", sa.BigInteger(), nullable=False),
        sa.Column("estimated_duration_seconds", sa.Integer(), nullable=False),
        sa.Column(
            "is_client_price", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "grants_authority", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "readable_by_legal_agents",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "requires_payment_before_start",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("quote_id", sa.String(length=32), nullable=True),
        sa.Column("invoice_id", sa.String(length=32), nullable=True),
        sa.Column("quoted_step_count", sa.Integer(), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft','active','paused','completed','cancelled')",
            name="ck_legal_work_plan_status",
        ),
        sa.CheckConstraint(
            "cost_label = 'firm_internal_cost'", name="ck_legal_work_plan_cost_label"
        ),
        sa.CheckConstraint("is_client_price = false", name="ck_legal_work_plan_not_client_price"),
        sa.CheckConstraint("grants_authority = false", name="ck_legal_work_plan_grants_nothing"),
        sa.CheckConstraint(
            "readable_by_legal_agents = false",
            name="ck_legal_work_plan_hidden_from_legal_agents",
        ),
        sa.CheckConstraint("estimated_cost_minor >= 0", name="ck_legal_work_plan_cost_nonneg"),
        sa.CheckConstraint("estimated_duration_seconds >= 0", name="ck_legal_work_plan_dur_nonneg"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_legal_work_plan_currency"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["professional_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["profile_id"], ["lawyer_profiles.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_legal_work_plans_owner_principal_id",
        "legal_work_plans",
        ["owner_principal_id"],
    )
    op.create_index("ix_legal_work_plans_profile_id", "legal_work_plans", ["profile_id"])
    op.create_index(
        "ix_legal_work_plans_professional_agent_id",
        "legal_work_plans",
        ["professional_agent_id"],
    )
    op.create_index("ix_legal_work_plans_matter_id", "legal_work_plans", ["matter_id"])
    op.create_index(
        "ix_legal_work_plans_matter_owner",
        "legal_work_plans",
        ["matter_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_work_plan_steps",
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
        sa.Column("work_plan_id", sa.String(length=32), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("desired_output", sa.String(length=128), nullable=False),
        sa.Column("source_scope", sa.String(length=128), nullable=False),
        sa.Column(
            "relevant_dates", postgresql.JSONB, server_default="{}", nullable=False
        ),
        sa.Column(
            "input_scope_refs", postgresql.JSONB, server_default="{}", nullable=False
        ),
        sa.Column(
            "depends_on_step_ids", postgresql.JSONB, server_default="[]", nullable=False
        ),
        sa.Column(
            "cost_label",
            sa.String(length=32),
            server_default="firm_internal_cost",
            nullable=False,
        ),
        sa.Column("estimated_cost_minor", sa.BigInteger(), nullable=False),
        sa.Column("estimated_duration_seconds", sa.Integer(), nullable=False),
        sa.Column(
            "requires_payment_before_start",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("quote_id", sa.String(length=32), nullable=True),
        sa.Column("invoice_id", sa.String(length=32), nullable=True),
        sa.Column("work_order_id", sa.String(length=32), nullable=True),
        sa.Column("work_product_id", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("blocked_reason", sa.String(length=256), nullable=True),
        sa.CheckConstraint("step_order >= 1", name="ck_legal_work_plan_step_order_pos"),
        sa.CheckConstraint(
            "cost_label = 'firm_internal_cost'",
            name="ck_legal_work_plan_step_cost_label",
        ),
        sa.CheckConstraint(
            "estimated_cost_minor >= 0", name="ck_legal_work_plan_step_cost_nonneg"
        ),
        sa.CheckConstraint(
            "estimated_duration_seconds >= 0", name="ck_legal_work_plan_step_dur_nonneg"
        ),
        sa.CheckConstraint(
            "status IN ('pending','held_payment','blocked_dependency','running',"
            "'completed','partial','failed','invalidated','cancelled')",
            name="ck_legal_work_plan_step_status",
        ),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"]),
        sa.ForeignKeyConstraint(["quote_id"], ["billing_quotes.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.ForeignKeyConstraint(["work_plan_id"], ["legal_work_plans.id"]),
        sa.ForeignKeyConstraint(["work_product_id"], ["legal_work_products.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "work_plan_id", "step_order", name="uq_legal_work_plan_step_order"
        ),
    )
    op.create_index(
        "ix_legal_work_plan_steps_work_plan_id",
        "legal_work_plan_steps",
        ["work_plan_id"],
    )
    op.create_index(
        "ix_legal_work_plan_steps_owner_principal_id",
        "legal_work_plan_steps",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_work_plan_steps_work_order_id",
        "legal_work_plan_steps",
        ["work_order_id"],
    )

    op.create_table(
        "legal_bulk_review_sets",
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
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("profile_id", sa.String(length=32), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("set_version", sa.Integer(), nullable=False),
        sa.Column("set_hash", sa.String(length=64), nullable=False),
        sa.Column("screening_id", sa.String(length=32), nullable=False),
        sa.Column("substantive_consent_id", sa.String(length=32), nullable=False),
        sa.Column("total_documents", sa.Integer(), nullable=False),
        sa.Column("total_stages", sa.Integer(), nullable=False),
        sa.Column("approved_stages", sa.Integer(), nullable=False),
        sa.Column("current_stage", sa.Integer(), nullable=False),
        sa.Column("stage_budget_minor", sa.BigInteger(), nullable=False),
        sa.Column("estimated_cost_minor", sa.BigInteger(), nullable=False),
        sa.Column("estimated_duration_seconds", sa.Integer(), nullable=False),
        sa.Column(
            "cost_label",
            sa.String(length=32),
            server_default="firm_internal_cost",
            nullable=False,
        ),
        sa.Column("is_sampled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("sampling_label", sa.String(length=128), nullable=True),
        sa.Column("conclusion_allowed", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("set_conclusion", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "max_delegation_depth", sa.Integer(), server_default="0", nullable=False
        ),
        sa.CheckConstraint("set_version >= 1", name="ck_bulk_review_set_version_pos"),
        sa.CheckConstraint("total_documents >= 1", name="ck_bulk_review_total_docs_pos"),
        sa.CheckConstraint("total_stages >= 1", name="ck_bulk_review_total_stages_pos"),
        sa.CheckConstraint(
            "approved_stages >= 0 AND approved_stages <= total_stages",
            name="ck_bulk_review_approved_stages_bounds",
        ),
        sa.CheckConstraint(
            "current_stage >= 0 AND current_stage <= total_stages",
            name="ck_bulk_review_current_stage_bounds",
        ),
        sa.CheckConstraint("stage_budget_minor >= 0", name="ck_bulk_review_stage_budget_nonneg"),
        sa.CheckConstraint("estimated_cost_minor >= 0", name="ck_bulk_review_est_cost_nonneg"),
        sa.CheckConstraint("estimated_duration_seconds >= 0", name="ck_bulk_review_est_dur_nonneg"),
        sa.CheckConstraint(
            "cost_label = 'firm_internal_cost'", name="ck_bulk_review_cost_label"
        ),
        sa.CheckConstraint("max_delegation_depth = 0", name="ck_bulk_review_no_delegation"),
        sa.CheckConstraint(
            "status IN ('draft','in_progress','awaiting_stage_approval','completed','cancelled')",
            name="ck_bulk_review_status",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["profile_id"], ["lawyer_profiles.id"]),
        sa.ForeignKeyConstraint(["screening_id"], ["conflict_screenings.id"]),
        sa.ForeignKeyConstraint(["substantive_consent_id"], ["substantive_consents.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_legal_bulk_review_sets_owner_principal_id",
        "legal_bulk_review_sets",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_bulk_review_sets_profile_id",
        "legal_bulk_review_sets",
        ["profile_id"],
    )
    op.create_index("ix_legal_bulk_review_sets_matter_id", "legal_bulk_review_sets", ["matter_id"])
    op.create_index(
        "ix_legal_bulk_review_sets_work_order_id",
        "legal_bulk_review_sets",
        ["work_order_id"],
    )
    op.create_index(
        "ix_legal_bulk_review_sets_matter_owner",
        "legal_bulk_review_sets",
        ["matter_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_bulk_review_doc_coverage",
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
        sa.Column("bulk_review_set_id", sa.String(length=32), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("document_id", sa.String(length=32), nullable=False),
        sa.Column("document_version_id", sa.String(length=32), nullable=False),
        sa.Column("document_sha256", sa.String(length=64), nullable=False),
        sa.Column("stage_number", sa.Integer(), nullable=False),
        sa.Column("coverage_status", sa.String(length=16), nullable=False),
        sa.Column("is_sampled", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "findings_summary", postgresql.JSONB, server_default="{}", nullable=False
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("updated_by_user_id", sa.String(length=32), nullable=True),
        sa.CheckConstraint("stage_number >= 1", name="ck_bulk_review_doc_stage_pos"),
        sa.CheckConstraint(
            "coverage_status IN ('unread','read','partial','failed')",
            name="ck_bulk_review_doc_coverage_status",
        ),
        sa.ForeignKeyConstraint(["bulk_review_set_id"], ["legal_bulk_review_sets.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["private_documents.id"]),
        sa.ForeignKeyConstraint(["document_version_id"], ["private_document_versions.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "bulk_review_set_id", "document_id", name="uq_bulk_review_set_doc"
        ),
    )
    op.create_index(
        "ix_legal_bulk_review_doc_coverage_bulk_review_set_id",
        "legal_bulk_review_doc_coverage",
        ["bulk_review_set_id"],
    )
    op.create_index(
        "ix_legal_bulk_review_doc_coverage_owner_principal_id",
        "legal_bulk_review_doc_coverage",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_bulk_review_doc_coverage_matter_id",
        "legal_bulk_review_doc_coverage",
        ["matter_id"],
    )
    op.create_index(
        "ix_legal_bulk_review_doc_coverage_document_id",
        "legal_bulk_review_doc_coverage",
        ["document_id"],
    )

    op.create_table(
        "legal_web_research_findings",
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
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=False),
        sa.Column("minimized_query", sa.String(length=256), nullable=False),
        sa.Column("redactions", postgresql.JSONB, server_default="[]", nullable=False),
        sa.Column("jurisdiction", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("snippet", sa.Text(), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("url_source", sa.String(length=24), nullable=False),
        sa.Column("source_api", sa.String(length=64), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("rights_note", sa.String(length=512), nullable=False),
        sa.Column(
            "provenance_class",
            sa.String(length=32),
            server_default="untrusted_web_finding",
            nullable=False,
        ),
        sa.Column(
            "is_official_authority", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("corpus_identifier", sa.String(length=64), nullable=True),
        sa.Column(
            "requires_exact_human_review",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
        sa.Column("verified_by_professional_id", sa.String(length=32), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "url_source IN ('search_adapter','firm_member')",
            name="ck_web_finding_url_source",
        ),
        sa.CheckConstraint(
            "provenance_class = 'untrusted_web_finding'",
            name="ck_web_finding_provenance_untrusted",
        ),
        sa.CheckConstraint(
            "is_official_authority = false", name="ck_web_finding_never_official"
        ),
        sa.CheckConstraint("corpus_identifier IS NULL", name="ck_web_finding_no_corpus_id"),
        sa.CheckConstraint(
            "requires_exact_human_review = true",
            name="ck_web_finding_exact_human_review",
        ),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["verified_by_professional_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_legal_web_research_findings_owner_principal_id",
        "legal_web_research_findings",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_web_research_findings_matter_id",
        "legal_web_research_findings",
        ["matter_id"],
    )
    op.create_index(
        "ix_legal_web_research_findings_work_order_id",
        "legal_web_research_findings",
        ["work_order_id"],
    )
    op.create_index(
        "ix_legal_web_findings_work_order",
        "legal_web_research_findings",
        ["work_order_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_negotiation_authorities",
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
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("profile_id", sa.String(length=32), nullable=False),
        sa.Column("professional_agent_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("client_user_id", sa.String(length=32), nullable=False),
        sa.Column("engagement_reference", sa.String(length=128), nullable=False),
        sa.Column("counterparty_name", sa.String(length=255), nullable=False),
        sa.Column("approved_channel", sa.String(length=128), nullable=True),
        sa.Column("objectives", postgresql.JSONB, server_default="[]", nullable=False),
        sa.Column("limits", postgresql.JSONB, server_default="{}", nullable=False),
        sa.Column(
            "allowed_concessions", postgresql.JSONB, server_default="[]", nullable=False
        ),
        sa.Column(
            "excluded_terms", postgresql.JSONB, server_default="[]", nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("authority_hash", sa.String(length=64), nullable=False),
        sa.Column("client_approved_hash", sa.String(length=64), nullable=True),
        sa.Column("client_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft','active','revoked','expired')",
            name="ck_negotiation_authority_status",
        ),
        sa.ForeignKeyConstraint(["client_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["professional_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["profile_id"], ["lawyer_profiles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_legal_negotiation_authorities_owner_principal_id",
        "legal_negotiation_authorities",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_negotiation_authorities_profile_id",
        "legal_negotiation_authorities",
        ["profile_id"],
    )
    op.create_index(
        "ix_legal_negotiation_authorities_professional_agent_id",
        "legal_negotiation_authorities",
        ["professional_agent_id"],
    )
    op.create_index(
        "ix_legal_negotiation_authorities_matter_id",
        "legal_negotiation_authorities",
        ["matter_id"],
    )
    op.create_index(
        "ix_legal_negotiation_authorities_client_user_id",
        "legal_negotiation_authorities",
        ["client_user_id"],
    )
    op.create_index(
        "ix_legal_neg_auth_matter_owner",
        "legal_negotiation_authorities",
        ["matter_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_negotiation_positions",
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
        sa.Column("negotiation_authority_id", sa.String(length=32), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=True),
        sa.Column("position_kind", sa.String(length=48), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("terms_body", postgresql.JSONB, server_default="{}", nullable=False),
        sa.Column("terms_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "action_mode",
            sa.String(length=24),
            server_default="human_required",
            nullable=False,
        ),
        sa.Column(
            "is_binding_or_settlement",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("client_exact_approval_hash", sa.String(length=64), nullable=True),
        sa.Column("client_approved_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("client_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("professional_exact_approval_id", sa.String(length=32), nullable=True),
        sa.Column("professional_approved_hash", sa.String(length=64), nullable=True),
        sa.Column("professional_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("channel", sa.String(length=128), nullable=True),
        sa.Column(
            "channel_approved", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "external_contact_blocked",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
        sa.Column(
            "drafted_by_agent_type",
            sa.String(length=24),
            server_default="legal",
            nullable=False,
        ),
        sa.Column("dispatched_by_actor_type", sa.String(length=24), nullable=True),
        sa.Column("dispatched_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outbox_receipt_reference", sa.String(length=128), nullable=True),
        sa.Column(
            "client_visible_receipt",
            sa.Boolean(),
            server_default="true",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "action_mode IN ('human_required','automatic')",
            name="ck_neg_position_action_mode",
        ),
        sa.CheckConstraint(
            "NOT is_binding_or_settlement OR action_mode = 'human_required'",
            name="ck_neg_position_binding_human_required",
        ),
        sa.CheckConstraint(
            "external_contact_blocked = true",
            name="ck_neg_position_legal_agent_no_external",
        ),
        sa.CheckConstraint(
            "dispatched_by_actor_type IS NULL OR "
            "dispatched_by_actor_type IN ('professional_human','professional_agent')",
            name="ck_neg_position_dispatcher_role",
        ),
        sa.CheckConstraint(
            "status IN ('draft','awaiting_approvals','approved','dispatched',"
            "'rejected','withdrawn')",
            name="ck_neg_position_status",
        ),
        sa.ForeignKeyConstraint(["client_approved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["dispatched_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(
            ["negotiation_authority_id"], ["legal_negotiation_authorities.id"]
        ),
        sa.ForeignKeyConstraint(["professional_exact_approval_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_legal_negotiation_positions_negotiation_authority_id",
        "legal_negotiation_positions",
        ["negotiation_authority_id"],
    )
    op.create_index(
        "ix_legal_negotiation_positions_owner_principal_id",
        "legal_negotiation_positions",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_negotiation_positions_matter_id",
        "legal_negotiation_positions",
        ["matter_id"],
    )
    op.create_index(
        "ix_legal_neg_pos_auth",
        "legal_negotiation_positions",
        ["negotiation_authority_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_filing_packages",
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
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("profile_id", sa.String(length=32), nullable=False),
        sa.Column("professional_agent_id", sa.String(length=32), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column("client_user_id", sa.String(length=32), nullable=False),
        sa.Column("work_order_id", sa.String(length=32), nullable=True),
        sa.Column("engagement_reference", sa.String(length=128), nullable=False),
        sa.Column("forum", sa.String(length=255), nullable=False),
        sa.Column("jurisdiction", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column(
            "forms_and_bundles", postgresql.JSONB, server_default="[]", nullable=False
        ),
        sa.Column("checklist", postgresql.JSONB, server_default="[]", nullable=False),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("computed_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "deadline_status",
            sa.String(length=32),
            server_default="unconfirmed_candidate",
            nullable=False,
        ),
        sa.Column("filing_fee_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "filing_fee_currency",
            sa.String(length=3),
            server_default="USD",
            nullable=False,
        ),
        sa.Column("fee_authority_reference", sa.String(length=128), nullable=True),
        sa.Column("client_authorized_hash", sa.String(length=64), nullable=True),
        sa.Column("client_authorized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("professional_approved_hash", sa.String(length=64), nullable=True),
        sa.Column("professional_approved_by_user_id", sa.String(length=32), nullable=True),
        sa.Column("professional_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "professional_confirmed_forum_deadline_fees",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "deadline_status IN ('unconfirmed_candidate','confirmed')",
            name="ck_filing_package_deadline_status",
        ),
        sa.CheckConstraint("filing_fee_minor >= 0", name="ck_filing_package_fee_nonneg"),
        sa.CheckConstraint("filing_fee_currency ~ '^[A-Z]{3}$'", name="ck_filing_package_currency"),
        sa.CheckConstraint(
            "status IN ('draft','client_authorized','ready_to_submit',"
            "'submitted','confirmed','failed','cancelled')",
            name="ck_filing_package_status",
        ),
        sa.ForeignKeyConstraint(["client_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["professional_agent_id"], ["agent_identities.id"]),
        sa.ForeignKeyConstraint(["professional_approved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["profile_id"], ["lawyer_profiles.id"]),
        sa.ForeignKeyConstraint(["work_order_id"], ["legal_work_orders.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_legal_filing_packages_owner_principal_id",
        "legal_filing_packages",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_filing_packages_profile_id", "legal_filing_packages", ["profile_id"]
    )
    op.create_index(
        "ix_legal_filing_packages_professional_agent_id",
        "legal_filing_packages",
        ["professional_agent_id"],
    )
    op.create_index(
        "ix_legal_filing_packages_matter_id", "legal_filing_packages", ["matter_id"]
    )
    op.create_index(
        "ix_legal_filing_packages_client_user_id",
        "legal_filing_packages",
        ["client_user_id"],
    )
    op.create_index(
        "ix_legal_filing_pkg_matter_owner",
        "legal_filing_packages",
        ["matter_id", "owner_principal_id"],
    )

    op.create_table(
        "legal_filing_submissions",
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
        sa.Column("filing_package_id", sa.String(length=32), nullable=False),
        sa.Column("owner_principal_id", sa.String(length=96), nullable=False),
        sa.Column("matter_id", sa.String(length=32), nullable=False),
        sa.Column(
            "action_mode",
            sa.String(length=24),
            server_default="human_required",
            nullable=False,
        ),
        sa.Column("action_identity", sa.String(length=128), nullable=False),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("submission_channel", sa.String(length=32), nullable=False),
        sa.Column("submitted_by_user_id", sa.String(length=32), nullable=False),
        sa.Column("receipt_reference", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reconciliation_notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "action_mode = 'human_required'",
            name="ck_filing_submission_always_human_required",
        ),
        sa.CheckConstraint(
            "submission_channel IN ('verified_forum_adapter','manual_with_receipt')",
            name="ck_filing_submission_channel",
        ),
        sa.CheckConstraint(
            "status IN ('draft','submitted','uncertain','confirmed','failed')",
            name="ck_filing_submission_status",
        ),
        sa.ForeignKeyConstraint(["filing_package_id"], ["legal_filing_packages.id"]),
        sa.ForeignKeyConstraint(["matter_id"], ["inquiries.id"]),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("action_identity", name="uq_legal_filing_action_identity"),
    )
    op.create_index(
        "ix_legal_filing_submissions_filing_package_id",
        "legal_filing_submissions",
        ["filing_package_id"],
    )
    op.create_index(
        "ix_legal_filing_submissions_owner_principal_id",
        "legal_filing_submissions",
        ["owner_principal_id"],
    )
    op.create_index(
        "ix_legal_filing_submissions_matter_id",
        "legal_filing_submissions",
        ["matter_id"],
    )
    op.create_index(
        "ix_legal_filing_sub_pkg",
        "legal_filing_submissions",
        ["filing_package_id", "owner_principal_id"],
    )

    # Idempotently seed the 4 Phase 2 & Phase 3 task types as DRAFT (never enabled).
    phase_seeds = [
        (
            "00000000000000000000000000000201",
            "bulk_review",
            "LA-suite-bulk-review-v1",
            250000,
            1000000,
            1200000000,
            5000000000,
        ),
        (
            "00000000000000000000000000000202",
            "web_research",
            "LA-suite-web-research-v1",
            100000,
            400000,
            500000000,
            2000000000,
        ),
        (
            "00000000000000000000000000000203",
            "negotiation_support",
            "LA-suite-negotiation-support-v1",
            150000,
            500000,
            750000000,
            3000000000,
        ),
        (
            "00000000000000000000000000000204",
            "filing_preparation",
            "LA-suite-filing-preparation-v1",
            150000,
            500000,
            750000000,
            3000000000,
        ),
    ]
    for (
        row_id,
        task_type,
        suite_ref,
        def_tok,
        max_tok,
        def_cost,
        max_cost,
    ) in phase_seeds:
        op.execute(
            sa.text(
                """
                INSERT INTO legal_task_type_versions (
                    id, revision, task_type, version, capability_version_id, state,
                    enabled_scopes, required_inputs, allowed_tools, output_schema,
                    validators, default_max_tokens, max_tokens_ceiling,
                    default_max_cost_usd_nanos, max_cost_usd_nanos_ceiling,
                    default_max_clarification_rounds, max_clarification_rounds_ceiling,
                    evaluation_suite_ref
                )
                VALUES (
                    :id, 1, :task_type, '1',
                    (SELECT id FROM legal_agent_capability_versions
                     WHERE version_key = 'platform-legal-v1' LIMIT 1),
                    'draft',
                    '[]'::jsonb,
                    '["matter_id","represented_party","jurisdiction"]'::jsonb,
                    '["evidence_adapter","private_documents","readings"]'::jsonb,
                    'legal-assessment-2',
                    '["citation_validator","currentness_validator","boundary_validator"]'::jsonb,
                    :def_tok, :max_tok, :def_cost, :max_cost, 3, 6, :suite_ref
                )
                ON CONFLICT (task_type, version) DO NOTHING
                """
            ).bindparams(
                id=row_id,
                task_type=task_type,
                def_tok=def_tok,
                max_tok=max_tok,
                def_cost=def_cost,
                max_cost=max_cost,
                suite_ref=suite_ref,
            )
        )


def downgrade() -> None:
    """Remove Phase 2/3 draft task-type seeds and drop Phase 2/3 & work plan tables."""
    op.execute(
        sa.text(
            "DELETE FROM legal_task_type_versions "
            "WHERE task_type IN "
            "('bulk_review','web_research','negotiation_support','filing_preparation') "
            "AND version = '1'"
        )
    )
    op.drop_table("legal_filing_submissions")
    op.drop_table("legal_filing_packages")
    op.drop_table("legal_negotiation_positions")
    op.drop_table("legal_negotiation_authorities")
    op.drop_table("legal_web_research_findings")
    op.drop_table("legal_bulk_review_doc_coverage")
    op.drop_table("legal_bulk_review_sets")
    op.drop_table("legal_work_plan_steps")
    op.drop_table("legal_work_plans")
