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
    evaluation_evidence: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default=DRAFT, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdvisoryCategoryApproval(Base, IdMixin, TimestampMixin):
    """A recorded human approval bound to one category content hash. Recording one
    never changes the category state; a separate explicit transition does."""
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
    statement: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    evidence_refs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)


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
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    output_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
