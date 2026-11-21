"""Firm-owned specialist legal agents, work orders, revisions, and private work products.

Implements the M8 core data contracts:
- LegalAgentCapabilityVersion: platform-supplied component versions + SHA-256 hash.
- LegalTaskTypeVersion: versioned catalogue entries seeded as draft (never enabled).
- LegalAgentInstance: distinct agent_type='legal', unique per (owner_principal_id, task_type),
  firm-only inbox/identity, zero client-facing channel, not publicly discoverable.
- LegalWorkOrder & LegalWorkOrderRevision: typed, idempotent handoff to one child DurableTask
  with max_delegation_depth=0, context-by-reference manifest, and immutable authority ceiling.
- LegalWorkProduct: versioned, firm-private, AI-prepared, unreviewed output with resolved
  input manifest, invalidation-on-change tracking, and optional tracked-change DOCX diff payload.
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

LEGAL_AGENT_TYPE = "legal"

INITIAL_TASK_TYPES: tuple[str, ...] = (
    "legal_research",
    "contract_review",
    "document_summary",
    "document_comparison",
    "legal_drafting",
    "citation_check",
)

TASK_TYPE_LABELS: dict[str, str] = {
    "legal_research": "legal research",
    "contract_review": "contract review",
    "document_summary": "document summary",
    "document_comparison": "document comparison",
    "legal_drafting": "legal drafting",
    "citation_check": "citation check",
}

CAPABILITY_STATES: tuple[str, ...] = ("draft", "evaluated", "enabled", "suspended")
TASK_TYPE_STATES: tuple[str, ...] = ("draft", "evaluated", "enabled", "suspended")
INSTANCE_STATES: tuple[str, ...] = ("active", "paused", "suspended")

WORK_ORDER_STATES: tuple[str, ...] = (
    "proposed",
    "submitted",
    "refused",
    "working",
    "waiting_clarification",
    "delivered",
    "returned",
    "cancelled",
    "expired",
    "failed",
    "invalidated",
)
WORK_ORDER_TERMINAL_STATES: frozenset[str] = frozenset(
    {"refused", "delivered", "cancelled", "expired", "failed", "invalidated"}
)
WORK_ORDER_IN_FLIGHT_STATES: frozenset[str] = frozenset(
    {"proposed", "submitted", "working", "waiting_clarification"}
)

WORK_PRODUCT_STATUSES: tuple[str, ...] = ("complete", "partial", "no_supported_result")

WORK_ORDER_MESSAGE_TYPES: tuple[str, ...] = (
    "work_order",
    "work_order_update",
    "clarification_request",
    "task_update",
    "result",
    "cancel",
    "receipt",
    "error",
)


class LegalAgentCapabilityVersion(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Platform-supplied capability bundle shared across firm instances.

    Firm-supplied or external capabilities are refused at both application and DB layers.
    """

    __tablename__ = "legal_agent_capability_versions"
    __table_args__ = (
        CheckConstraint("supplier = 'platform'", name="ck_legal_cap_platform_supplier"),
        CheckConstraint(
            "state IN ('draft','evaluated','enabled','suspended')",
            name="ck_legal_cap_state",
        ),
    )

    version_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    supplier: Mapped[str] = mapped_column(String(32), default="platform", nullable=False)
    model_version: Mapped[str] = mapped_column(String(128), nullable=False)
    prompts_version: Mapped[str] = mapped_column(String(128), nullable=False)
    validators_version: Mapped[str] = mapped_column(String(128), nullable=False)
    retrieval_version: Mapped[str] = mapped_column(String(128), nullable=False)
    extraction_version: Mapped[str] = mapped_column(String(128), nullable=False)
    orchestration_version: Mapped[str] = mapped_column(String(128), nullable=False)
    component_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    evaluation_evidence_refs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    suspension_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LegalTaskTypeVersion(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Versioned catalogue entry for one kind of legal work.

    All six initial task types are seeded as draft and never enabled by default.
    """

    __tablename__ = "legal_task_type_versions"
    __table_args__ = (
        UniqueConstraint("task_type", "version", name="uq_legal_task_type_version"),
        CheckConstraint(
            "state IN ('draft','evaluated','enabled','suspended')",
            name="ck_legal_task_type_state",
        ),
    )

    task_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), default="1", nullable=False)
    capability_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("legal_agent_capability_versions.id"), nullable=True
    )
    state: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    enabled_scopes: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    required_inputs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    allowed_tools: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    output_schema: Mapped[str] = mapped_column(
        String(128), default="legal-assessment-2", nullable=False
    )
    validators: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    default_max_tokens: Mapped[int] = mapped_column(BigInteger, default=100000, nullable=False)
    max_tokens_ceiling: Mapped[int] = mapped_column(BigInteger, default=400000, nullable=False)
    default_max_cost_usd_nanos: Mapped[int] = mapped_column(
        BigInteger, default=500000000, nullable=False
    )
    max_cost_usd_nanos_ceiling: Mapped[int] = mapped_column(
        BigInteger, default=2000000000, nullable=False
    )
    default_max_clarification_rounds: Mapped[int] = mapped_column(
        Integer, default=3, nullable=False
    )
    max_clarification_rounds_ceiling: Mapped[int] = mapped_column(
        Integer, default=6, nullable=False
    )
    evaluation_suite_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    suspension_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LegalAgentInstance(Base, IdMixin, TimestampMixin, RevisionMixin):
    """One firm-owned specialist legal agent bound to exactly one task type.

    Distinct agent_type='legal', firm-only inbox, zero client-facing channel,
    and never publicly discoverable.
    """

    __tablename__ = "legal_agent_instances"
    __table_args__ = (
        UniqueConstraint(
            "owner_principal_id", "task_type", name="uq_legal_agent_owner_task_type"
        ),
        CheckConstraint("agent_type = 'legal'", name="ck_legal_agent_type"),
        CheckConstraint("client_facing_channel = false", name="ck_legal_agent_no_client_channel"),
        CheckConstraint("public_discoverable = false", name="ck_legal_agent_not_public"),
        CheckConstraint(
            "status IN ('active','paused','suspended')",
            name="ck_legal_agent_instance_status",
        ),
    )

    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), unique=True, nullable=False
    )
    agent_type: Mapped[str] = mapped_column(String(16), default=LEGAL_AGENT_TYPE, nullable=False)
    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    owner_org_id: Mapped[str | None] = mapped_column(
        ForeignKey("organisations.id"), nullable=True, index=True
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("lawyer_profiles.id"), nullable=False, index=True
    )
    professional_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False, index=True
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    capability_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_agent_capability_versions.id"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    client_attribution: Mapped[str] = mapped_column(String(255), nullable=False)
    inbox_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    client_facing_channel: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    public_discoverable: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    card_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    suspension_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LegalWorkOrder(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Typed, versioned assignment from a firm's professional agent to its legal agent.

    Always executes with max_delegation_depth=0 (a legal agent cannot assign work onward)
    as exactly one child DurableTask, with context passed by reference.
    """

    __tablename__ = "legal_work_orders"
    __table_args__ = (
        UniqueConstraint(
            "owner_principal_id", "idempotency_key", name="uq_legal_work_order_idem"
        ),
        CheckConstraint("max_delegation_depth = 0", name="ck_legal_work_order_no_delegation"),
        CheckConstraint(
            "state IN ('proposed','submitted','refused','working','waiting_clarification',"
            "'delivered','returned','cancelled','expired','failed','invalidated')",
            name="ck_legal_work_order_state",
        ),
        Index("ix_legal_work_orders_matter_owner", "matter_id", "owner_principal_id"),
    )

    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    instructing_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    instructing_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    legal_agent_instance_id: Mapped[str] = mapped_column(
        ForeignKey("legal_agent_instances.id"), nullable=False, index=True
    )
    legal_agent_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    task_type_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_task_type_versions.id"), nullable=False
    )
    capability_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_agent_capability_versions.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # Matter and typed task fields (never inferred from narrative).
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    represented_party: Mapped[str] = mapped_column(String(255), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False)
    source_scope: Mapped[str] = mapped_column(String(128), default="official", nullable=False)
    relevant_dates: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    desired_output: Mapped[str] = mapped_column(String(128), nullable=False)
    input_scope_refs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    resolved_manifest: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )

    # Inherited authority bindings and immutable ceiling snapshot.
    policy_config_id: Mapped[str] = mapped_column(
        ForeignKey("agent_configurations.id"), nullable=False
    )
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    screening_id: Mapped[str] = mapped_column(
        ForeignKey("conflict_screenings.id"), nullable=False
    )
    screening_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    substantive_consent_id: Mapped[str] = mapped_column(
        ForeignKey("substantive_consents.id"), nullable=False
    )
    substantive_consent_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_mandates.id"), nullable=True
    )
    authority_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    authority_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # Durable task tree linkage.
    durable_task_id: Mapped[str] = mapped_column(
        ForeignKey("durable_tasks.id"), unique=True, nullable=False
    )
    parent_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("durable_tasks.id"), nullable=True, index=True
    )

    # Limits and budget reservation ceiling.
    max_delegation_depth: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_clarification_rounds: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    clarification_rounds_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    clarifications: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    budget_max_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    budget_max_cost_usd_nanos: Mapped[int] = mapped_column(BigInteger, nullable=False)
    budget_reserved_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    budget_reserved_cost_usd_nanos: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    budget_used_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    budget_used_cost_usd_nanos: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Lifecycle state & inert late-result archive.
    state: Mapped[str] = mapped_column(String(32), default="working", nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    late_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )


class LegalWorkOrderRevision(Base, IdMixin, TimestampMixin):
    """Append-only revision ledger for work order mutations and authority decisions."""

    __tablename__ = "legal_work_order_revisions"
    __table_args__ = (
        UniqueConstraint("work_order_id", "revision", name="uq_legal_work_order_revision"),
    )

    work_order_id: Mapped[str] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    change_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    input_scope_refs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    resolved_manifest: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    authority_decision: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    authority_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LegalWorkProduct(Base, IdMixin, TimestampMixin, RevisionMixin):
    """Versioned, firm-private output produced by a legal agent on a work order.

    Never sent directly to clients. Tracks resolved input versions/hashes so
    authority, screening, reading, or confirmed-fact changes invalidate it.
    """

    __tablename__ = "legal_work_products"
    __table_args__ = (
        UniqueConstraint(
            "work_order_id", "product_version", name="uq_legal_work_product_version"
        ),
        CheckConstraint("is_private = true", name="ck_legal_work_product_private"),
        CheckConstraint(
            "status IN ('complete','partial','no_supported_result')",
            name="ck_legal_work_product_status",
        ),
        Index("ix_legal_work_products_matter_owner", "matter_id", "owner_principal_id"),
    )

    work_order_id: Mapped[str] = mapped_column(
        ForeignKey("legal_work_orders.id"), nullable=False, index=True
    )
    work_order_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    product_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    owner_principal_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    matter_id: Mapped[str] = mapped_column(
        ForeignKey("inquiries.id"), nullable=False, index=True
    )
    legal_agent_instance_id: Mapped[str] = mapped_column(
        ForeignKey("legal_agent_instances.id"), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    capability_version_id: Mapped[str] = mapped_column(
        ForeignKey("legal_agent_capability_versions.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="complete", nullable=False)
    is_private: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    ai_prepared: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    human_reviewed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    archived_inert: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    body: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    validation_results: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    limits: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    unresolved_issues: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    resolved_input_manifest: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    invalidated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    invalidation_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    docx_diff_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
