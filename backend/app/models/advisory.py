"""Advisory categories and admission receipts (docs/11 section 2, tasks 5.13 and 6.13).

An `AdvisoryCategoryVersion` is DATA. Nothing is seeded and nothing ships active
(D36): jurisdictions, topics and permitted claim kinds exist only because an
operator created a draft and distinct authorised humans approved it. Two later
human gates are recorded as separate approvals and never auto-advance a state:
  `pilot_entry`  (task 10.7, assisted-pilot entry) -> `approved_for_pilot`
  `activation`   (task 10.15, category release)    -> `active`

`AdviceAdmissionDecision` is the receipt of one evaluation of tri-state
predicates; it binds the category version and hash it was evaluated under.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, RevisionMixin, TimestampMixin

DRAFT = "draft"
APPROVED_FOR_PILOT = "approved_for_pilot"
ACTIVE = "active"
SUSPENDED = "suspended"
RETIRED = "retired"
CATEGORY_STATES = (DRAFT, APPROVED_FOR_PILOT, ACTIVE, SUSPENDED, RETIRED)

TRANSITIONS: dict[str, frozenset[str]] = {
    DRAFT: frozenset({APPROVED_FOR_PILOT, RETIRED}),
    APPROVED_FOR_PILOT: frozenset({ACTIVE, RETIRED}),
    ACTIVE: frozenset({SUSPENDED, RETIRED}),
    SUSPENDED: frozenset({ACTIVE, RETIRED}),
    RETIRED: frozenset(),
}

APPROVAL_PILOT_ENTRY = "pilot_entry"
APPROVAL_ACTIVATION = "activation"
APPROVAL_KINDS = (APPROVAL_PILOT_ENTRY, APPROVAL_ACTIVATION)

ADMIT_AUTOMATIC = "admit_automatic"
REVIEW_REQUIRED = "review_required"
NOT_ADMITTED = "not_admitted"
DECISIONS = (ADMIT_AUTOMATIC, REVIEW_REQUIRED, NOT_ADMITTED)


class AdvisoryCategoryVersion(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "advisory_category_versions"
    __table_args__ = (
        UniqueConstraint("category_key", "version", name="uq_advisory_category_version"),
        CheckConstraint(
            "state IN ('draft','approved_for_pilot','active','suspended','retired')",
            name="ck_advisory_category_state"),
        Index("ix_advisory_category_state", "state"),
    )
    category_key: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # {"jurisdictions": [...], "topic_families": [...], "issue_families": [...],
    #  "party_roles": [...]}
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    required_facts: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    required_source_classes: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # {"currentness_required": bool, "applicability_required": bool}
    source_checks: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    permitted_claim_kinds: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    permitted_recommendation_types: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Case-insensitive phrases: a match in the generated output makes it inadmissible.
    prohibited_outputs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Case-insensitive phrases in the request or output that force exact review.
    review_triggers: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Typed evaluation evidence record (Req 19.8, 22.7); free-text lists are refused.
    evaluation_evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    evaluation_evidence_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Required activation metadata (Req 19.12).
    contract_family: Mapped[str | None] = mapped_column(String(128), nullable=True)
    supported_languages: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    qualified_approvers: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    generator_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validator_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    producing_pipeline_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(24), default=DRAFT, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdvisoryCategoryApproval(Base, IdMixin, TimestampMixin):
    """A recorded qualified-approver approval bound to one category content hash
    and exact typed evaluation hash. Recording one never changes category state."""
    __tablename__ = "advisory_category_approvals"
    __table_args__ = (
        UniqueConstraint("category_version_id", "approver_user_id", "kind", "content_hash",
                         name="uq_advisory_approval"),
        CheckConstraint("kind IN ('pilot_entry','activation')", name="ck_advisory_approval_kind"),
    )
    category_version_id: Mapped[str] = mapped_column(
        ForeignKey("advisory_category_versions.id"), index=True, nullable=False)
    approver_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_evidence_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verified_scope: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    statement: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    evidence_refs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)


class AdvisoryCategoryTransitionReceipt(Base, IdMixin, TimestampMixin):
    """Immutable operational transition receipt; sole activation grant (Req 19.6)."""
    __tablename__ = "advisory_category_transition_receipts"
    __table_args__ = (
        CheckConstraint(
            "prior_state IN ('draft','approved_for_pilot','active','suspended','retired')",
            name="ck_advisory_receipt_prior_state"),
        CheckConstraint(
            "resulting_state IN ('draft','approved_for_pilot','active','suspended','retired')",
            name="ck_advisory_receipt_resulting_state"),
        Index("ix_advisory_receipt_category", "category_version_id", "created_at"),
    )
    category_version_id: Mapped[str] = mapped_column(
        ForeignKey("advisory_category_versions.id"), index=True, nullable=False)
    category_key: Mapped[str] = mapped_column(String(64), nullable=False)
    category_version: Mapped[int] = mapped_column(Integer, nullable=False)
    prior_state: Mapped[str] = mapped_column(String(24), nullable=False)
    resulting_state: Mapped[str] = mapped_column(String(24), nullable=False)
    operator_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    roadmap_approval_record_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    qualified_approvers: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    category_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    producing_pipeline_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    receipt_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AdviceAdmissionDecision(Base, IdMixin, TimestampMixin):
    """Receipt of one admission evaluation (supplements AuthorityDecision)."""
    __tablename__ = "advice_admission_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('admit_automatic','review_required','not_admitted')",
            name="ck_admission_decision"),
        Index("ix_admission_plan", "plan_id", "run_number"),
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    plan_id: Mapped[str] = mapped_column(ForeignKey("research_plans.id"), nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # evaluate (first admission) | release_recheck
    kind: Mapped[str] = mapped_column(String(16), default="evaluate", nullable=False)
    # The decision this one re-evaluates; the bound version is read from it.
    bound_decision_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    category_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("advisory_category_versions.id"), nullable=True)
    category_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The authority bound at first admission: permitted sets, version and hash.
    bound_authority: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    # The narrower of the bound and current authority actually applied.
    effective_authority: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    predicates: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    boundary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    # {issue_id: "automatic" | "review"}
    per_issue: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    # Server-side recommendation-type labels by finding id (planner labels never grant).
    finding_labels: Mapped[dict[str, str | None]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    autonomous_release_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    generator_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validator_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    output_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class EvaluationRun(Base, IdMixin, TimestampMixin):
    """A recorded evaluation of one exact pipeline on one exact dataset.

    Written once by the release runner, never through the public API. The run
    hash and the gate results are computed by the server from the stored case
    results, so a category's evaluation evidence must name a run that exists and
    must carry exactly the gate results the server computed for it.
    """
    __tablename__ = "evaluation_runs"
    __table_args__ = (UniqueConstraint("run_hash", name="uq_evaluation_runs_run_hash"),)

    run_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    pipeline_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    case_count: Mapped[int] = mapped_column(Integer, nullable=False)
    case_results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    gate_results: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(255), nullable=False)
