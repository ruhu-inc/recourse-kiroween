"""SQLAlchemy models for Legal Agents Phase 2 (M9), Phase 3 (M10), and Work Plans.

Implements:
- LegalWorkPlan & LegalWorkPlanStep: coordinated multi-step work plans with internal
  cost estimates strictly labeled `firm_internal_cost` (never a client price) and optional
  payment-before-start linkage to billing quotes/invoices.
- BulkReviewSet & BulkReviewDocumentCoverage: versioned multi-document review sets with
  per-document coverage ledger (`unread` | `read` | `partial` | `failed`), staged budget
  approval, and set-level conclusion gating.
- WebResearchFinding: governed open-web research findings stored strictly as untrusted
  data (`provenance_class='untrusted_web_finding'`), never official legal authority,
  always requiring exact human review for client-bound reliance.
- NegotiationAuthority & NegotiationPosition: matter-bound client negotiation authority
  and draft/dispatched negotiation positions where legal agents are strictly blocked
  from external contact and binding/settlement positions require both client and
  professional exact-terms approval.
- FilingPackage & FilingSubmission: matter-bound filing packages where agent-computed
  deadlines start as `unconfirmed_candidate` and filing submissions are ALWAYS
  `human_required` under an idempotent `action_identity`.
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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin
from app.models.legal_agents import INITIAL_TASK_TYPES

PHASE_TASK_TYPES: tuple[str, ...] = (
    "bulk_review",
    "web_research",
    "negotiation_support",
    "filing_preparation",
)
ALL_LEGAL_TASK_TYPES: tuple[str, ...] = INITIAL_TASK_TYPES + PHASE_TASK_TYPES

PHASE_TASK_TYPE_LABELS: dict[str, str] = {
    "bulk_review": "bulk review",
    "web_research": "open-web research",
    "negotiation_support": "negotiation support",
    "filing_preparation": "filing preparation",
}

COST_LABEL_FIRM_INTERNAL = "firm_internal_cost"

WORK_PLAN_STATES: tuple[str, ...] = (
    "draft",
    "active",
    "paused",
    "completed",
    "cancelled",
)
WORK_PLAN_STEP_STATES: tuple[str, ...] = (
    "pending",
    "held_payment",
    "blocked_dependency",
    "running",
    "completed",
    "partial",
    "failed",
    "invalidated",
    "cancelled",
)

BULK_REVIEW_STATUSES: tuple[str, ...] = (
    "draft",
    "in_progress",
    "awaiting_stage_approval",
    "completed",
    "cancelled",
)
BULK_DOC_COVERAGE_STATES: tuple[str, ...] = ("unread", "read", "partial", "failed")

WEB_FINDING_PROVENANCE = "untrusted_web_finding"
WEB_URL_SOURCES: tuple[str, ...] = ("search_adapter", "firm_member")

NEGOTIATION_AUTHORITY_STATES: tuple[str, ...] = ("draft", "active", "revoked", "expired")
NEGOTIATION_POSITION_STATES: tuple[str, ...] = (
    "draft",
    "awaiting_approvals",
    "approved",
    "dispatched",
    "rejected",
    "withdrawn",
)
NEGOTIATION_ACTION_MODES: tuple[str, ...] = ("human_required", "automatic")

FILING_DEADLINE_STATES: tuple[str, ...] = ("unconfirmed_candidate", "confirmed")
FILING_PACKAGE_STATES: tuple[str, ...] = (
    "draft",
    "client_authorized",
    "ready_to_submit",
    "submitted",
    "confirmed",
    "failed",
    "cancelled",
)
FILING_SUBMISSION_CHANNELS: tuple[str, ...] = (
    "verified_forum_adapter",
    "manual_with_receipt",
)
FILING_SUBMISSION_STATES: tuple[str, ...] = (
    "draft",
    "submitted",
    "uncertain",
    "confirmed",
    "failed",
)


class LegalWorkPlan(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Coordinated multi-step legal work plan owned by a firm's professional agent.

    Grants no authority on its own, stays unreadable to legal agents, and labels
    estimates strictly as `firm_internal_cost` (never a client price).
    """

    __tablename__ = "legal_work_plans"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','active','paused','completed','cancelled')",
            name="ck_legal_work_plan_status",
        ),
        CheckConstraint(
            "cost_label = 'firm_internal_cost'",
            name="ck_legal_work_plan_cost_label",
        ),
        CheckConstraint("is_client_price = false", name="ck_legal_work_plan_not_client_price"),
        CheckConstraint("grants_authority = false", name="ck_legal_work_plan_grants_nothing"),
        CheckConstraint(
            "readable_by_legal_agents = false",
            name="ck_legal_work_plan_hidden_from_legal_agents",
        ),
        CheckConstraint("estimated_cost_minor >= 0", name="ck_legal_work_plan_cost_nonneg"),
        CheckConstraint("estimated_duration_seconds >= 0", name="ck_legal_work_plan_dur_nonneg"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_legal_work_plan_currency"),
        Index("ix_legal_work_plans_matter_owner", "matter_id", "owner_principal_id"),
    )

    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), nullable=False, index=True
    )
    professional_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False, index=True
    )
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    represented_party: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    cost_label: Mapped[str] = mapped_column(
        String(32),
        default=COST_LABEL_FIRM_INTERNAL,
        server_default=COST_LABEL_FIRM_INTERNAL,
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="USD", server_default="USD", nullable=False
    )
    estimated_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    estimated_duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_client_price: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    grants_authority: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    readable_by_legal_agents: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    requires_payment_before_start: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    quote_id: Mapped[str | None] = mapped_column(ForeignKey("billing_quotes.id"), nullable=True)
    invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("billing_invoices.id"), nullable=True
    )
    quoted_step_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LegalWorkPlanStep(Base, IdMixin, TimestampMixin, RevisionMixin):
    """One ordered work order inside a LegalWorkPlan with explicit dependencies."""

    __tablename__ = "legal_work_plan_steps"
    __table_args__ = (
        UniqueConstraint("work_plan_id", "step_order", name="uq_legal_work_plan_step_order"),
        CheckConstraint("step_order >= 1", name="ck_legal_work_plan_step_order_pos"),
        CheckConstraint(
            "cost_label = 'firm_internal_cost'",
            name="ck_legal_work_plan_step_cost_label",
        ),
        CheckConstraint("estimated_cost_minor >= 0", name="ck_legal_work_plan_step_cost_nonneg"),
        CheckConstraint(
            "estimated_duration_seconds >= 0", name="ck_legal_work_plan_step_dur_nonneg"
        ),
        CheckConstraint(
            "status IN ('pending','held_payment','blocked_dependency','running',"
            "'completed','partial','failed','invalidated','cancelled')",
            name="ck_legal_work_plan_step_status",
        ),
    )

    work_plan_id: Mapped[str] = mapped_column(
        ForeignKey("legal_work_plans.id"), nullable=False, index=True
    )
    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    desired_output: Mapped[str] = mapped_column(String(128), nullable=False)
    source_scope: Mapped[str] = mapped_column(String(128), default="official", nullable=False)
    relevant_dates: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    input_scope_refs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    depends_on_step_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    cost_label: Mapped[str] = mapped_column(
        String(32),
        default=COST_LABEL_FIRM_INTERNAL,
        server_default=COST_LABEL_FIRM_INTERNAL,
        nullable=False,
    )
    estimated_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    estimated_duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requires_payment_before_start: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    quote_id: Mapped[str | None] = mapped_column(ForeignKey("billing_quotes.id"), nullable=True)
    invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("billing_invoices.id"), nullable=True
    )
    work_order_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=True, index=True
    )
    work_product_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_work_products.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    blocked_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)


class BulkReviewSet(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Versioned multi-document review set governed by staged budget and coverage checks."""

    __tablename__ = "legal_bulk_review_sets"
    __table_args__ = (
        CheckConstraint("set_version >= 1", name="ck_bulk_review_set_version_pos"),
        CheckConstraint("total_documents >= 1", name="ck_bulk_review_total_docs_pos"),
        CheckConstraint("total_stages >= 1", name="ck_bulk_review_total_stages_pos"),
        CheckConstraint(
            "approved_stages >= 0 AND approved_stages <= total_stages",
            name="ck_bulk_review_approved_stages_bounds",
        ),
        CheckConstraint(
            "current_stage >= 0 AND current_stage <= total_stages",
            name="ck_bulk_review_current_stage_bounds",
        ),
        CheckConstraint("stage_budget_minor >= 0", name="ck_bulk_review_stage_budget_nonneg"),
        CheckConstraint("estimated_cost_minor >= 0", name="ck_bulk_review_est_cost_nonneg"),
        CheckConstraint("estimated_duration_seconds >= 0", name="ck_bulk_review_est_dur_nonneg"),
        CheckConstraint(
            "cost_label = 'firm_internal_cost'", name="ck_bulk_review_cost_label"
        ),
        CheckConstraint("max_delegation_depth = 0", name="ck_bulk_review_no_delegation"),
        CheckConstraint(
            "status IN ('draft','in_progress','awaiting_stage_approval','completed','cancelled')",
            name="ck_bulk_review_status",
        ),
        Index("ix_legal_bulk_review_sets_matter_owner", "matter_id", "owner_principal_id"),
    )

    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), nullable=False, index=True
    )
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    work_order_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    set_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    screening_id: Mapped[str] = mapped_column(
        ForeignKey("conflict_screenings.id"), nullable=False
    )
    substantive_consent_id: Mapped[str] = mapped_column(
        ForeignKey("substantive_consents.id"), nullable=False
    )
    total_documents: Mapped[int] = mapped_column(Integer, nullable=False)
    total_stages: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    approved_stages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_stage: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stage_budget_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    estimated_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    estimated_duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_label: Mapped[str] = mapped_column(
        String(32),
        default=COST_LABEL_FIRM_INTERNAL,
        server_default=COST_LABEL_FIRM_INTERNAL,
        nullable=False,
    )
    is_sampled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    sampling_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    conclusion_allowed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    set_conclusion: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    max_delegation_depth: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )


class BulkReviewDocumentCoverage(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Per-document coverage ledger row within a BulkReviewSet."""

    __tablename__ = "legal_bulk_review_doc_coverage"
    __table_args__ = (
        UniqueConstraint("bulk_review_set_id", "document_id", name="uq_bulk_review_set_doc"),
        CheckConstraint("stage_number >= 1", name="ck_bulk_review_doc_stage_pos"),
        CheckConstraint(
            "coverage_status IN ('unread','read','partial','failed')",
            name="ck_bulk_review_doc_coverage_status",
        ),
    )

    bulk_review_set_id: Mapped[str] = mapped_column(
        ForeignKey("legal_bulk_review_sets.id"), nullable=False, index=True
    )
    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("private_documents.id"), nullable=False, index=True
    )
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("private_document_versions.id"), nullable=False
    )
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(16), default="unread", nullable=False)
    is_sampled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    findings_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class WebResearchFinding(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Governed open-web finding stored strictly as untrusted data, never official authority."""

    __tablename__ = "legal_web_research_findings"
    __table_args__ = (
        CheckConstraint(
            "url_source IN ('search_adapter','firm_member')",
            name="ck_web_finding_url_source",
        ),
        CheckConstraint(
            "provenance_class = 'untrusted_web_finding'",
            name="ck_web_finding_provenance_untrusted",
        ),
        CheckConstraint(
            "is_official_authority = false",
            name="ck_web_finding_never_official",
        ),
        CheckConstraint(
            "corpus_identifier IS NULL",
            name="ck_web_finding_no_corpus_id",
        ),
        CheckConstraint(
            "requires_exact_human_review = true",
            name="ck_web_finding_exact_human_review",
        ),
        Index("ix_legal_web_findings_work_order", "work_order_id", "owner_principal_id"),
    )

    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    work_order_id: Mapped[str] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=False, index=True
    )
    minimized_query: Mapped[str] = mapped_column(String(256), nullable=False)
    redactions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    jurisdiction: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    snippet: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    url_source: Mapped[str] = mapped_column(String(24), nullable=False)
    source_api: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rights_note: Mapped[str] = mapped_column(
        String(512), default="public_web_unverified_rights", nullable=False
    )
    provenance_class: Mapped[str] = mapped_column(
        String(32),
        default=WEB_FINDING_PROVENANCE,
        server_default=WEB_FINDING_PROVENANCE,
        nullable=False,
    )
    is_official_authority: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    corpus_identifier: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requires_exact_human_review: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    verified_by_professional_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class NegotiationAuthority(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Matter-bound client negotiation authority with explicit limits and lifetime."""

    __tablename__ = "legal_negotiation_authorities"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','active','revoked','expired')",
            name="ck_negotiation_authority_status",
        ),
        Index("ix_legal_neg_auth_matter_owner", "matter_id", "owner_principal_id"),
    )

    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), nullable=False, index=True
    )
    professional_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False, index=True
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    client_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    engagement_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    counterparty_name: Mapped[str] = mapped_column(String(255), nullable=False)
    approved_channel: Mapped[str | None] = mapped_column(String(128), nullable=True)
    objectives: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    limits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    allowed_concessions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    excluded_terms: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    authority_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    client_approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NegotiationPosition(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Negotiation draft or counter-proposal prepared under a NegotiationAuthority.

    Legal agents may draft only (`external_contact_blocked = true`); outbound dispatch
    occurs only via an approved channel through the firm's professional agent or human.
    Binding/settlement positions always require both client and professional exact approval.
    """

    __tablename__ = "legal_negotiation_positions"
    __table_args__ = (
        CheckConstraint(
            "action_mode IN ('human_required','automatic')",
            name="ck_neg_position_action_mode",
        ),
        CheckConstraint(
            "NOT is_binding_or_settlement OR action_mode = 'human_required'",
            name="ck_neg_position_binding_human_required",
        ),
        CheckConstraint(
            "external_contact_blocked = true",
            name="ck_neg_position_legal_agent_no_external",
        ),
        CheckConstraint(
            "dispatched_by_actor_type IS NULL OR "
            "dispatched_by_actor_type IN ('professional_human','professional_agent')",
            name="ck_neg_position_dispatcher_role",
        ),
        CheckConstraint(
            "status IN ('draft','awaiting_approvals','approved','dispatched',"
            "'rejected','withdrawn')",
            name="ck_neg_position_status",
        ),
        Index("ix_legal_neg_pos_auth", "negotiation_authority_id", "owner_principal_id"),
    )

    negotiation_authority_id: Mapped[str] = mapped_column(
        ForeignKey("legal_negotiation_authorities.id"), nullable=False, index=True
    )
    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    work_order_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=True
    )
    position_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    terms_body: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    terms_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action_mode: Mapped[str] = mapped_column(
        String(24), default="human_required", server_default="human_required", nullable=False
    )
    is_binding_or_settlement: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    client_exact_approval_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_approved_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    client_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    professional_exact_approval_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    professional_approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    professional_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    channel: Mapped[str | None] = mapped_column(String(128), nullable=True)
    channel_approved: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    external_contact_blocked: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    drafted_by_agent_type: Mapped[str] = mapped_column(
        String(24), default="legal", server_default="legal", nullable=False
    )
    dispatched_by_actor_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    dispatched_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outbox_receipt_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    client_visible_receipt: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)


class FilingPackage(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Matter-bound court/registry filing package with exact client and professional gates."""

    __tablename__ = "legal_filing_packages"
    __table_args__ = (
        CheckConstraint(
            "deadline_status IN ('unconfirmed_candidate','confirmed')",
            name="ck_filing_package_deadline_status",
        ),
        CheckConstraint("filing_fee_minor >= 0", name="ck_filing_package_fee_nonneg"),
        CheckConstraint("filing_fee_currency ~ '^[A-Z]{3}$'", name="ck_filing_package_currency"),
        CheckConstraint(
            "status IN ('draft','client_authorized','ready_to_submit',"
            "'submitted','confirmed','failed','cancelled')",
            name="ck_filing_package_status",
        ),
        Index("ix_legal_filing_pkg_matter_owner", "matter_id", "owner_principal_id"),
    )

    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), nullable=False, index=True
    )
    professional_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False, index=True
    )
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    client_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    work_order_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=True
    )
    engagement_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    forum: Mapped[str] = mapped_column(String(255), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    forms_and_bundles: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    checklist: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    computed_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deadline_status: Mapped[str] = mapped_column(
        String(32),
        default="unconfirmed_candidate",
        server_default="unconfirmed_candidate",
        nullable=False,
    )
    filing_fee_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    filing_fee_currency: Mapped[str] = mapped_column(
        String(3), default="USD", server_default="USD", nullable=False
    )
    fee_authority_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    client_authorized_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_authorized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    professional_approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    professional_approved_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    professional_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    professional_confirmed_forum_deadline_fees: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)


class FilingSubmission(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Idempotent filing submission record. ALWAYS `human_required` (never automatic)."""

    __tablename__ = "legal_filing_submissions"
    __table_args__ = (
        UniqueConstraint("action_identity", name="uq_legal_filing_action_identity"),
        CheckConstraint(
            "action_mode = 'human_required'",
            name="ck_filing_submission_always_human_required",
        ),
        CheckConstraint(
            "submission_channel IN ('verified_forum_adapter','manual_with_receipt')",
            name="ck_filing_submission_channel",
        ),
        CheckConstraint(
            "status IN ('draft','submitted','uncertain','confirmed','failed')",
            name="ck_filing_submission_status",
        ),
        Index("ix_legal_filing_sub_pkg", "filing_package_id", "owner_principal_id"),
    )

    filing_package_id: Mapped[str] = mapped_column(
        ForeignKey("legal_filing_packages.id"), nullable=False, index=True
    )
    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    action_mode: Mapped[str] = mapped_column(
        String(24), default="human_required", server_default="human_required", nullable=False
    )
    action_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    submission_channel: Mapped[str] = mapped_column(String(32), nullable=False)
    submitted_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    receipt_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconciliation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
