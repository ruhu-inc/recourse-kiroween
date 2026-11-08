"""Strict `legal-assessment-2` models (docs/10 section 6, docs/11 sections 4, 6).

Models carry what was asserted; application validators (validators.py) DETERMINE
coverage and release outcome. Nothing here trusts a model-selected status.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.legal.assessment.evidence import Binds, Currentness, QuoteRole
from app.legal.assessment.hashing import canonical_hash

SCHEMA_VERSION = "legal-assessment-2"

ClaimKind = Literal[
    "document_observation",
    "legal_rule",
    "application",
    "commercial_suggestion",
    "service_information",
]
ReleaseOutcome = Literal[
    "answer",
    "answer_partial",
    "ask_user",
    "lawyer_review",
    "evidence_gap",
    "wait_dependency",
    "blocked",
]
IssueOutcome = Literal[
    "answer", "ask_user", "lawyer_review", "evidence_gap", "wait_dependency", "blocked"
]
Attribution = Literal["automated_under_policy", "human_reviewed_exact", "human_authored"]
Priority = Literal["critical", "high", "medium", "low"]
OcrStatus = Literal["not_ocr", "ocr_confirmed", "ocr_unconfirmed"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class VersionRef(_Strict):
    id: str = Field(min_length=1)
    hash: str = Field(min_length=1)


class ReadingRef(_Strict):
    """Selected DocumentReadingVersion (docs/11 s4). Hashes bind the exact view."""

    document_version: VersionRef
    extraction_version: VersionRef
    reading_version_id: str = Field(min_length=1)
    reading_hash: str = Field(min_length=1)


class FactRef(_Strict):
    fact_id: str = Field(min_length=1)
    revision: int = Field(ge=0)


class RightsRef(_Strict):
    quotation_allowed: bool
    export_allowed: bool = False


class OpenAlvaryCitation(_Strict):
    provider: Literal["open_alvary"]
    source_id: str = Field(min_length=1)
    expression_id: str | None = None
    version_id: str = Field(min_length=1)
    anchor_id: str = Field(min_length=1)
    locator: str | None = None
    span_hash: str = Field(min_length=1)
    content_hash: str | None = None
    original_file_hash: str | None = None
    byte_start: int = Field(ge=0)
    byte_end: int = Field(ge=0)
    quote: str = Field(min_length=1)
    currentness: Currentness
    binds: Binds
    rights: RightsRef
    jurisdiction: str | None = None
    as_of: date | None = None
    checked_at: AwareDatetime | None = None


class LawyerAddedCitation(_Strict):
    provider: Literal["lawyer_added"]
    source_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    anchor_id: str = Field(min_length=1)
    verification_receipt_id: str = Field(min_length=1)
    span_hash: str = Field(min_length=1)
    byte_start: int = Field(ge=0)
    byte_end: int = Field(ge=0)
    quote: str = Field(min_length=1)
    jurisdiction: str | None = None
    relevant_date: date | None = None
    rights: RightsRef
    check_expires_at: AwareDatetime


LegalCitation = Annotated[OpenAlvaryCitation | LawyerAddedCitation, Field(discriminator="provider")]


class DocumentCitation(_Strict):
    provider: Literal["private_document"]
    document_version: VersionRef
    extraction_version: VersionRef
    reading_version_id: str = Field(min_length=1)
    reading_hash: str = Field(min_length=1)
    contract_set_ref: str | None = None
    anchor_id: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    byte_start: int = Field(ge=0)
    byte_end: int = Field(ge=0)
    quote: str = Field(min_length=1)
    quote_role: QuoteRole = "selected_text"
    ocr_status: OcrStatus = "not_ocr"
    viewer_ref: str | None = None


class LegacyEvidenceRecord(_Strict):
    """Legacy external evidence preserved verbatim but NEVER verified (migration)."""

    legacy_id: str
    state: Literal["unverified_legacy"] = "unverified_legacy"
    raw_json: str


class MigrationInfo(_Strict):
    from_version: str
    migrated_at: AwareDatetime
    requires_reverification: Literal[True] = True
    reading_selection: Literal["not_selected"] = "not_selected"
    unverified_legacy_evidence: int = Field(ge=0)
    dropped_review: bool = False
    legacy_payload_hash: str


class Finding(_Strict):
    id: str = Field(min_length=1)
    issue_id: str = Field(min_length=1)
    claim_kind: ClaimKind
    statement: str
    document_refs: list[DocumentCitation] = Field(default_factory=list)
    legal_refs: list[LegalCitation] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    rationale: str | None = None
    alternatives: list[str] = Field(default_factory=list)
    impact: str | None = None
    priority: Priority = "medium"
    priority_reasons: list[str] = Field(default_factory=list)
    recommendation: str | None = None
    # Findings whose standing depends on other findings / held issues.
    depends_on_findings: list[str] = Field(default_factory=list)
    unresolved_dependencies: list[str] = Field(default_factory=list)
    labelled_commercial: bool = False
    review_required: bool = False
    legacy_unverified: bool = False
    legacy_evidence_ids: list[str] = Field(default_factory=list)
    # Model-asserted only; recomputed by the validators.
    outcome: ReleaseOutcome = "answer"


class ResearchIssue(_Strict):
    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    needed_authority: list[str] = Field(default_factory=list)
    needed_facts: list[str] = Field(default_factory=list)
    needed_documents: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    evidence_found: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    completion_reason: str | None = None
    expenditure_units: int = Field(default=0, ge=0)
    requires_legal_evidence: bool = True
    # Gate inputs recorded by the orchestrator (not model-chosen outcomes).
    pending_question_ids: list[str] = Field(default_factory=list)
    dependency_wait: bool = False
    blocked_reason: str | None = None
    review_required: bool = False


class IssueCoverage(_Strict):
    issue_id: str
    outcome: IssueOutcome
    reason_codes: list[str] = Field(default_factory=list)
    finding_ids: list[str] = Field(default_factory=list)


class Option(_Strict):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    finding_ids: list[str] = Field(default_factory=list)
    recommended: bool = False


class Question(_Strict):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    why_it_matters: str = Field(min_length=1)
    issue_ids: list[str] = Field(default_factory=list)


class Summary(_Strict):
    text: str
    finding_ids: list[str] = Field(default_factory=list)
    status: Literal["supported", "withheld"] = "supported"


class Freshness(_Strict):
    assessed_at: AwareDatetime
    evidence_checked_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None


class ReviewRecord(_Strict):
    required_permission: str = Field(min_length=1)
    assigned_professional: str = Field(min_length=1)
    content_hash: str = Field(min_length=64, max_length=64)
    recipient: str = Field(min_length=1)
    fact_versions: list[FactRef] = Field(default_factory=list)
    document_versions: list[VersionRef] = Field(default_factory=list)
    reading_hashes: list[str] = Field(default_factory=list)
    contract_set_hash: str | None = None
    source_versions: list[VersionRef] = Field(default_factory=list)
    verification_receipt_ids: list[str] = Field(default_factory=list)
    admission_receipt_id: str | None = None
    policy_versions: list[str] = Field(default_factory=list)
    approved_at: AwareDatetime
    expires_at: AwareDatetime
    attribution: Literal["human_reviewed_exact", "human_authored"] = "human_reviewed_exact"


class UnansweredIssue(_Strict):
    issue_id: str
    outcome: IssueOutcome
    reasons: list[str] = Field(default_factory=list)


class Assessment(_Strict):
    schema_version: Literal["legal-assessment-2"] = "legal-assessment-2"
    assessment_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    matter_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    output_type: str = Field(min_length=1)
    selected_document_versions: list[VersionRef] = Field(default_factory=list)
    selected_readings: list[ReadingRef] = Field(default_factory=list)
    contract_set_ref: VersionRef | None = None
    admission_receipt_ref: str | None = None
    facts: list[FactRef] = Field(default_factory=list)
    jurisdiction: str | None = None
    assessment_date: date | None = None
    explanation_language: str = "en"
    advisory_policy_version: str | None = None
    issues: list[ResearchIssue] = Field(default_factory=list)
    coverage: list[IssueCoverage] = Field(default_factory=list)
    unanswered_issues: list[UnansweredIssue] = Field(default_factory=list)
    outcome: ReleaseOutcome
    access_blocked_reason: str | None = None
    summary: Summary
    findings: list[Finding] = Field(default_factory=list)
    options: list[Option] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    limits: list[str] = Field(default_factory=list)
    review: ReviewRecord | None = None
    attribution: Attribution = "automated_under_policy"
    freshness: Freshness
    migration: MigrationInfo | None = None
    legacy_evidence: list[LegacyEvidenceRecord] = Field(default_factory=list)

    def content_hash(self) -> str:
        return assessment_content_hash(self)


# Excluded from the exact-review hash: the review itself, and every field that is
# DERIVED from it or from validation (attribution label, outcome, coverage,
# unanswered list) plus freshness timestamps that move on every recheck. A review
# approves the substance (findings, options, summary, questions, limits, selected
# versions, facts); including the outcome would make a lawyer_review draft and its
# approved form hash differently, so no approval could ever match.
_HASH_EXCLUDED = (
    "review",
    "freshness",
    "attribution",
    "outcome",
    "coverage",
    "unanswered_issues",
)


def assessment_hash_payload(assessment: Assessment) -> dict[str, Any]:
    payload = assessment.model_dump(mode="json")
    for key in _HASH_EXCLUDED:
        payload.pop(key, None)
    return payload


def assessment_content_hash(assessment: Assessment) -> str:
    """Stable sha256 of the exact reviewed content (docs/10 s6 ReviewRecord)."""
    return canonical_hash(assessment_hash_payload(assessment))
