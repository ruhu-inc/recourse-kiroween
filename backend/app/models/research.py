"""Research plans, evidence ledger and stored legal assessments (docs/10 s4-s6, s8).

Privacy rules for this module:
- `ResearchPlan.question` and `ResearchIssue.question` are private matter text. They
  are stored only here and never logged, put in URLs, or sent to Open Alvary.
- `ResearchQueryRecord` holds ONLY queries that already passed the egress policy
  (minimised legal-issue text). Rejected phrasings are counted by reason code and
  their text is discarded.
- `EvidenceSnapshot` preserves the public-source unit fields from the response
  (docs/10 s2 "Response preservation"). A withdrawn unit's text is purged and only
  its hashes/identifiers remain as a tombstone.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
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

# Plan lifecycle. `waiting` and `ask_user` hold no worker; `completed` carries the
# release outcome; `blocked` is an access/configuration stop.
PLAN_STATES = ("queued", "running", "waiting", "ask_user", "completed", "blocked", "stale")
ISSUE_STATES = (
    "pending", "retrieved", "evidence_gap", "wait_dependency", "ask_user", "blocked", "stale",
    "superseded",
)
SNAPSHOT_STATES = ("active", "stale", "withdrawn", "mismatch", "unusable")
ASSESSMENT_STATES = ("current", "stale", "superseded")


class ResearchPlan(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "research_plans"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id", "matter_id", "client_request_id", name="uq_research_plan_request"),
        UniqueConstraint("run_request_id", name="uq_research_plan_run_request"),
        Index("ix_research_plans_state_wait", "state", "wait_until"),
    )
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # The CURRENT run: the private conversation request/task/job executing the plan.
    run_request_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversation_requests.id"), nullable=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("durable_tasks.id"), nullable=True)
    run_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    review_scope_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_review_scopes.id"), nullable=True)
    reading_version_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    contract_set_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("contract_set_versions.id"), nullable=True)
    jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Explicit date, or `as_of_omitted` records the limitation (docs/10 s2).
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    as_of_omitted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    explanation_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    # [{fact_id, revision}] of the CONFIRMED facts the plan depends on.
    fact_refs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    budget: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="queued", nullable=False)
    stage: Mapped[str] = mapped_column(String(24), default="plan", nullable=False)
    # Release outcome of the latest completed run (legal-assessment-2 ReleaseOutcome).
    outcome: Mapped[str | None] = mapped_column(String(24), nullable=True)
    outcome_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_inputs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    wait_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wait_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # What the corpus looked like when the plan ended in an evidence gap. A later
    # recheck compares this fingerprint with current coverage (gradual publication).
    coverage_fingerprint: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    last_reply: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    gap_recheck: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    # Issue plan was produced (model call made); resumed runs never re-plan.
    planned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    # Research quality counters and count-only run metrics (R4.6, R6.2, R8.1).
    repair_rounds_used: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    support_calls_used: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)


ISSUE_ORIGINS = ("requested", "unasked", "planner")


class ResearchIssue(Base, IdMixin, TimestampMixin, RevisionMixin):
    __tablename__ = "research_issues"
    __table_args__ = (UniqueConstraint("plan_id", "key", name="uq_research_issue_key"),)
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(32), nullable=False)
    origin: Mapped[str] = mapped_column(
        String(16), default="planner", server_default="planner", nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # Confirmed fact ids only (never candidates).
    fact_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    document_anchor_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    source_classes: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Phrasings that PASSED the egress policy, in the order to try them.
    phrasings: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    # Codes (not text) of phrasings the application refused to send.
    rejected_codes: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    phrasing_cursor: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    completion_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    queries_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reformulations_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expansions_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ResearchQueryRecord(Base, IdMixin, TimestampMixin):
    __tablename__ = "research_queries"
    __table_args__ = (
        UniqueConstraint(
            "plan_id", "issue_id", "run_number", "kind", "query_hash", name="uq_research_query"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    issue_id: Mapped[str | None] = mapped_column(ForeignKey("research_issues.id"), nullable=True)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # coverage|retrieve|currentness
    query_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    q: Mapped[str | None] = mapped_column(String(512), nullable=True)
    filters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    transport: Mapped[str] = mapped_column(String(16), default="rest", nullable=False)
    pack_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    schema_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    coverage: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    degraded: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    revisions: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    applicability: Mapped[Any] = mapped_column(JSONB, nullable=True)
    units_returned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bytes_transmitted: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retry_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retrieved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EvidenceSnapshot(Base, IdMixin, TimestampMixin):
    """Preserved public-source evidence unit, keyed by anchor_id + span_hash."""

    __tablename__ = "evidence_snapshots"
    __table_args__ = (
        UniqueConstraint("plan_id", "anchor_id", "span_hash", name="uq_snapshot_anchor_span"),
        Index("ix_snapshots_source", "source_id"),
        Index("ix_snapshots_version", "version_id"),
        Index("ix_snapshots_anchor", "anchor_id"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    issue_id: Mapped[str | None] = mapped_column(ForeignKey("research_issues.id"), nullable=True)
    # Other live issues whose retrieval found this same passage. `issue_id` is the
    # first; a passage is stored once per plan (research-quality review, 2026-12-02).
    shared_issue_ids: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    query_id: Mapped[str | None] = mapped_column(
        ForeignKey("research_queries.id"), nullable=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(16), default="open_alvary", nullable=False)
    anchor_id: Mapped[str] = mapped_column(String(256), nullable=False)
    span_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    expression_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    version_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    locator: Mapped[Any] = mapped_column(JSONB, nullable=True)
    citation: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    jurisdiction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    official_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_retrieved_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_sha256: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Full cited span text (NULL after withdrawal: tombstone keeps hashes only).
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_start_byte: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    text_end_byte: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    start_byte: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    end_byte: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    licence: Mapped[Any] = mapped_column(JSONB, nullable=True)
    attribution_required: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    attribution_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    quotation_allowed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    currentness: Mapped[Any] = mapped_column(JSONB, nullable=True)
    authority: Mapped[Any] = mapped_column(JSONB, nullable=True)
    applicability: Mapped[Any] = mapped_column(JSONB, nullable=True)
    context: Mapped[Any] = mapped_column(JSONB, nullable=True)
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    state_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    check_result: Mapped[str | None] = mapped_column(String(24), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    newer_version_id: Mapped[str | None] = mapped_column(String(256), nullable=True)


class LegalAssessmentRevision(Base, IdMixin, TimestampMixin):
    """A stored, validator-recomputed legal-assessment-2 (one per plan run)."""

    __tablename__ = "legal_assessment_revisions"
    __table_args__ = (
        UniqueConstraint("plan_id", "run_number", name="uq_assessment_plan_run"),
        Index("ix_assessments_matter", "matter_id", "created_at"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    matter_id: Mapped[str] = mapped_column(ForeignKey("inquiries.id"), nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # The stable assessment id inside the payload is the plan id; `revision` counts runs.
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    draft_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Hashes of everything the assessment binds (facts, documents, readings, evidence).
    bindings: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    # Validator output: violation codes, removed finding ids, release decision.
    validation: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    reply: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="current", nullable=False)
    stale_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


class ChangeFeedCursor(Base, TimestampMixin):
    """Durable Open Alvary /changes resume token, one per deployment."""

    __tablename__ = "change_feed_cursors"
    deployment_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    resume_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    feed_epoch: Mapped[Any] = mapped_column(JSONB, nullable=True)
    events_consumed: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_polled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


DOCUMENT_COVERAGE_STATES = ("sent", "read", "partly_sent", "not_read_budget", "unreadable")


class ResearchDocumentCoverage(Base, IdMixin, TimestampMixin):
    """What a research run did with each clause unit of a selected reading
    (research-quality Requirement 5.5). Holds unit references and pages only,
    never document text.

    `sent`: the whole unit went to the drafting call. `read`: a read-window call
    saw the whole unit. `partly_sent`: only some of its passages fitted.
    `not_read_budget`: no model saw it, for budget. `unreadable`: no readable text.
    """

    __tablename__ = "research_document_coverage"
    __table_args__ = (
        UniqueConstraint("plan_id", "run_number", "reading_version_id", "unit_ref",
                         name="uq_research_document_coverage_unit"),
        CheckConstraint(
            "state IN ('sent', 'read', 'partly_sent', 'not_read_budget', 'unreadable')",
            name="ck_research_document_coverage_state"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    reading_version_id: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    first_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False)


class ResearchReadWindow(Base, IdMixin, TimestampMixin):
    """One stored read-window result (research-quality Requirement 5.4). A
    resumed run reuses it instead of calling the model again. Unit references
    only, never document text."""

    __tablename__ = "research_read_windows"
    __table_args__ = (
        UniqueConstraint("plan_id", "run_number", "window_index",
                         name="uq_research_read_window"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    window_index: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_refs: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # issue key -> unit refs the model found relevant, validated against unit_refs.
    relevant: Mapped[dict[str, list[str]]] = mapped_column(JSONB, nullable=False)
    result_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class ResearchModelOutput(Base, IdMixin, TimestampMixin):
    """A stored draft, repair-round or read-window result (research-quality R6.4), keyed by the
    hash of the exact prompt. A run that resumes or is retried after losing its
    lease reuses it instead of calling the model again, so a completed round is
    never repeated. Like the assessment it feeds, it may quote the person's
    documents; it is matter data and goes with the plan."""

    __tablename__ = "research_model_outputs"
    __table_args__ = (
        UniqueConstraint("plan_id", "kind", "input_hash", name="uq_research_model_output"),
        CheckConstraint("kind IN ('draft', 'repair', 'window')",
                        name="ck_research_model_output_kind"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class ResearchRunMetrics(Base, IdMixin, TimestampMixin):
    """Count-only metrics for one run of a plan (research-quality Requirement 8.1),
    including runs that end waiting or blocked. Never holds text."""

    __tablename__ = "research_run_metrics"
    __table_args__ = (
        UniqueConstraint("plan_id", "run_number", name="uq_research_run_metrics"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


REQUESTED_ITEM_DISPOSITIONS = (
    "answered", "lawyer_review", "ask_user", "evidence_gap", "not_applicable", "out_of_scope",
)
SUPPORT_VERDICTS = ("supported", "not_supported", "unclear", "unchecked")


class ResearchRequestedItem(Base, IdMixin, TimestampMixin):
    """One part of what the person explicitly asked for (research-quality R1).

    `text` is private matter text (at most 300 chars) and stays untrusted data.
    `disposition` is computed in application code from its mapped issues.
    """

    __tablename__ = "research_requested_items"
    __table_args__ = (
        UniqueConstraint("plan_id", "key", name="uq_research_requested_item_key"),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    key: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    issue_keys: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False)
    disposition: Mapped[str | None] = mapped_column(String(24), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    refused: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)


class ResearchSupportVerdict(Base, IdMixin, TimestampMixin):
    """Stored claim-support verdict bound by passage and statement hashes (R3.6).

    Holds hashes, verdict and a short reason only; never private matter text.
    """

    __tablename__ = "research_support_verdicts"
    __table_args__ = (
        UniqueConstraint(
            "plan_id", "run_number", "finding_key", "citation_ref",
            "passage_hash", "statement_hash",
            name="uq_research_support_verdict_key",
        ),
        CheckConstraint(
            "verdict IN ('supported', 'not_supported', 'unclear', 'unchecked')",
            name="ck_research_support_verdict_value",
        ),
    )
    plan_id: Mapped[str] = mapped_column(
        ForeignKey("research_plans.id"), index=True, nullable=False)
    run_number: Mapped[int] = mapped_column(Integer, nullable=False)
    finding_key: Mapped[str] = mapped_column(String(64), nullable=False)
    citation_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    passage_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    statement_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verdict: Mapped[str] = mapped_column(String(24), nullable=False)
    missing_condition: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
