"""Pure application validators that DETERMINE coverage and release outcome
(docs/10 sections 5-6, docs/11 sections 2, 6). No I/O; time is passed in.

The model proposes findings; this module decides which survive, each issue's
outcome and the top-level outcome. A model-declared outcome/coverage is only
compared against the computed one (mismatch is reported, computed wins).

Issue outcome precedence (first match wins, documented in ISSUE_PRECEDENCE):
    blocked > ask_user > wait_dependency > evidence_gap > lawyer_review > answer
 - blocked: concrete permission/safety stop recorded on the issue.
 - ask_user: user-resolvable inputs still pending (docs/10 s5: smallest facts first).
 - wait_dependency: temporary dependency failure; may resolve a gap, so it
   outranks evidence_gap.
 - evidence_gap: no surviving evidence-backed finding supports the issue.
 - lawyer_review: supported but needs exact professional review (policy flag,
   finding flag, or material lawyer_added reliance without a matching exact review).

Top-level outcome:
 - assessment-level access block -> blocked.
 - all issues answer -> answer.
 - at least one answer and at least one not -> answer_partial (lists unanswered).
 - none answer -> the highest-precedence issue outcome.
 - no issues at all -> evidence_gap (an empty answer is never supported).

Fixpoint: removing a finding can hold an issue, which can hold findings that
depend on it (depends_on_findings / unresolved_dependencies); iterate until stable.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from app.legal.assessment.evidence import (
    DocumentEvidenceFact,
    EvidenceFacts,
    LegalEvidenceFact,
)
from app.legal.assessment.hashing import sha256_hex
from app.legal.assessment.models import (
    Assessment,
    DocumentCitation,
    Finding,
    IssueCoverage,
    IssueOutcome,
    LawyerAddedCitation,
    OpenAlvaryCitation,
    ReleaseOutcome,
    ResearchIssue,
    Summary,
    UnansweredIssue,
    assessment_content_hash,
)

ISSUE_PRECEDENCE: tuple[IssueOutcome, ...] = (
    "blocked",
    "ask_user",
    "wait_dependency",
    "evidence_gap",
    "lawyer_review",
    "answer",
)

# Whole-contract clearance language. Flagged when any issue is unresolved, since a
# partial result must never imply the whole contract is cleared (docs/10 s5, 11 s2).
_CLEARANCE_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"\bsafe to sign\b",
        r"\b(?:you )?(?:can|may) (?:safely )?sign\b",
        r"\bready to sign\b",
        r"\bclear(?:ed)? to sign\b",
        r"\b(?:you )?(?:can|may) (?:safely )?proceed\b",
        r"\bno (?:issues|problems|concerns|risks) (?:found|identified|were found)\b",
        r"\bnothing (?:else )?to (?:worry|be concerned) about\b",
        r"\b(?:fully|entirely|wholly) (?:compliant|enforceable|lawful)\b",
        r"\bcontract is (?:fine|ok|okay|acceptable|compliant|valid)\b",
        r"\bwhole (?:contract|agreement) (?:is|has been) (?:reviewed|cleared)\b",
        r"\bno (?:other )?(?:exceptions|restrictions) (?:apply|exist)\b",
    )
)
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))


def normalise_text(text: str) -> str:
    cleaned = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH).casefold()
    return " ".join(cleaned.split())


def has_clearance_language(text: str) -> bool:
    norm = normalise_text(text)
    return any(p.search(norm) for p in _CLEARANCE_PATTERNS)


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    finding_id: str | None = None
    ref: str | None = None


# ----------------------------------------------------------------- citations


def _quote_matches(text: str, start: int, end: int, quote: str) -> bool:
    raw = text.encode("utf-8")
    if not (0 <= start < end <= len(raw)):
        return False
    try:
        return raw[start:end].decode("utf-8") == quote
    except UnicodeDecodeError:
        return False


def legal_fact_support_reason(fact: LegalEvidenceFact, now: datetime) -> str | None:
    """Why this resolved legal evidence cannot support a claim, or None if it can."""
    if fact.withdrawn:
        return "source_withdrawn"
    if fact.currentness == "not_in_force":
        return "not_in_force"
    if fact.currentness != "in_force":
        return "currentness_not_established"
    if fact.binds != "binds":
        return "applicability_not_established"
    if not fact.complete:
        return "incomplete_evidence"
    if fact.provider == "open_alvary":
        if fact.checked_at is None:
            return "currentness_unchecked"
    else:
        if not fact.verified:
            return "source_not_verified"
        if fact.check_expires_at is None or fact.check_expires_at <= now:
            return "verification_expired"
    return None


_SUPPORT_ERRORS: dict[str, tuple[str, str]] = {
    "not_supported": ("support_not_supported", "cited passage does not support the statement"),
    "unclear": ("support_unclear", "support from the cited passage is unclear"),
    "missing_condition": (
        "support_missing_condition",
        "statement omits a condition or exception stated in the passage",
    ),
    "unchecked": ("support_unchecked", "claim support could not be verified"),
}


def _check_support(
    evidence: EvidenceFacts, finding_id: str | None, anchor_id: str,
) -> list[Violation]:
    if finding_id is None:
        return []
    getter = getattr(evidence, "get_support", None)
    if getter is None:
        return []
    verdict = getter(finding_id, anchor_id)
    if verdict is None or verdict == "supported":
        return []
    code, msg = _SUPPORT_ERRORS.get(verdict, _SUPPORT_ERRORS["unchecked"])
    return [Violation(code, msg, finding_id, anchor_id)]


def check_legal_citation(
    cite: OpenAlvaryCitation | LawyerAddedCitation,
    evidence: EvidenceFacts,
    now: datetime,
    finding_id: str | None = None,
) -> list[Violation]:
    """Resolution + fidelity + support checks for one legal citation."""
    ref = cite.anchor_id

    def v(code: str, msg: str) -> list[Violation]:
        return [Violation(code, msg, finding_id, ref)]

    fact = evidence.get_legal(cite.provider, cite.anchor_id)
    if fact is None:
        return v("unresolved_legal_reference", "anchor not in the authorised evidence set")
    if fact.source_id != cite.source_id or fact.version_id != cite.version_id:
        return v("revision_mismatch", "source/version differs from stored evidence")
    if fact.span_hash != cite.span_hash:
        return v("span_hash_mismatch", "span hash differs from stored evidence")
    if isinstance(cite, OpenAlvaryCitation):
        if cite.content_hash is not None and fact.content_hash != cite.content_hash:
            return v("content_hash_mismatch", "content hash differs from stored evidence")
    else:
        if fact.verification_receipt_id != cite.verification_receipt_id:
            return v("verification_receipt_mismatch", "receipt differs from stored evidence")
    if cite.byte_start == cite.byte_end:
        return v("quote_not_found", "quote could not be located in the evidence")
    if not _quote_matches(fact.text, cite.byte_start, cite.byte_end, cite.quote):
        return v("quote_not_in_evidence", "quote not found at the stated byte range")
    if not fact.rights.quotation_allowed:
        return v("rights_prohibit_quote", "source rights do not permit quoting")
    reason = legal_fact_support_reason(fact, now)
    if reason is not None:
        return v(reason, f"legal evidence cannot support a claim: {reason}")
    return _check_support(evidence, finding_id, ref)


def check_document_citation(
    cite: DocumentCitation,
    evidence: EvidenceFacts,
    assessment: Assessment,
    finding_id: str | None = None,
) -> list[Violation]:
    ref = cite.anchor_id

    def v(code: str, msg: str) -> list[Violation]:
        return [Violation(code, msg, finding_id, ref)]

    fact: DocumentEvidenceFact | None = evidence.get_document(cite.anchor_id)
    if fact is None:
        return v("unresolved_document_reference", "anchor not in the authorised evidence set")
    if (
        fact.document_version_id != cite.document_version.id
        or fact.document_hash != cite.document_version.hash
        or fact.extraction_version_id != cite.extraction_version.id
        or fact.extraction_hash != cite.extraction_version.hash
        or fact.reading_version_id != cite.reading_version_id
        or fact.reading_hash != cite.reading_hash
    ):
        return v("revision_mismatch", "document/extraction/reading differs from stored evidence")
    if not any(
        r.reading_version_id == cite.reading_version_id and r.reading_hash == cite.reading_hash
        for r in assessment.selected_readings
    ):
        return v("reading_not_selected", "citation is outside the selected reading")
    if cite.byte_start == cite.byte_end:
        return v("quote_not_found", "quote could not be located in the evidence")
    if not _quote_matches(fact.text, cite.byte_start, cite.byte_end, cite.quote):
        return v("quote_not_in_evidence", "quote not found at the stated byte range")
    if fact.quote_role != cite.quote_role:
        return v("quote_role_mismatch", "quote role differs from stored evidence")
    if cite.ocr_status == "ocr_unconfirmed" or not fact.confirmed:
        return v("unconfirmed_extraction", "extracted text is not confirmed")
    return _check_support(evidence, finding_id, ref)


_SUPPORT_CODES = frozenset(code for code, _ in _SUPPORT_ERRORS.values())


def _without_unsupported(
    finding: Finding, assessment: Assessment, evidence: EvidenceFacts, now: datetime,
) -> tuple[Finding, list[Violation]]:
    """Research-quality R3.3: a citation that fails only the claim-support check is
    dropped from its finding. The finding stays while another citation supports it;
    the claim-kind rules then remove one left without the evidence it needs. Any
    other citation failure still removes the whole finding."""
    dropped: list[Violation] = []
    legal = []
    for lcite in finding.legal_refs:
        vs = check_legal_citation(lcite, evidence, now, finding.id)
        if vs and all(v.code in _SUPPORT_CODES for v in vs):
            dropped.extend(vs)
        else:
            legal.append(lcite)
    docs = []
    for dcite in finding.document_refs:
        vs = check_document_citation(dcite, evidence, assessment, finding.id)
        if vs and all(v.code in _SUPPORT_CODES for v in vs):
            dropped.extend(vs)
        else:
            docs.append(dcite)
    if not dropped:
        return finding, []
    return finding.model_copy(update={"legal_refs": legal, "document_refs": docs}), dropped


# ------------------------------------------------------------------ findings


def check_finding(
    finding: Finding,
    assessment: Assessment,
    evidence: EvidenceFacts,
    now: datetime,
) -> list[Violation]:
    """Claim-kind evidence rules (docs/10 s6). Does not look at any review."""
    fid = finding.id
    out: list[Violation] = []
    kind = finding.claim_kind

    if finding.legacy_unverified:
        return [Violation("unverified_legacy_evidence", "re-verification required", fid)]

    for dcite in finding.document_refs:
        out.extend(check_document_citation(dcite, evidence, assessment, fid))
    legal_violations: list[Violation] = []
    for lcite in finding.legal_refs:
        legal_violations.extend(check_legal_citation(lcite, evidence, now, fid))
    out.extend(legal_violations)

    if kind in ("legal_rule", "application") and not finding.statement.strip():
        out.append(Violation("empty_substantive_answer", "empty legal statement", fid))
    if kind != "service_information" and not finding.statement.strip():
        out.append(Violation("empty_statement", "statement is empty", fid))

    if kind == "document_observation":
        if not finding.document_refs:
            out.append(Violation("document_evidence_required", "needs document evidence", fid))
        elif all(c.quote_role != "selected_text" for c in finding.document_refs):
            out.append(
                Violation("non_operative_text_as_operative", "no selected-text support", fid)
            )
    elif kind == "legal_rule":
        if not finding.legal_refs:
            code = (
                "private_document_cannot_prove_law"
                if finding.document_refs
                else ("legal_evidence_required")
            )
            out.append(Violation(code, "legal rule needs permitted legal evidence", fid))
    elif kind == "application":
        if not finding.legal_refs:
            out.append(
                Violation("legal_evidence_required", "application needs legal evidence", fid)
            )
        if not finding.document_refs and not finding.fact_ids:
            out.append(
                Violation("dependencies_required", "application needs fact/document support", fid)
            )
    elif kind == "commercial_suggestion":
        if not finding.labelled_commercial:
            out.append(
                Violation("commercial_suggestion_unlabelled", "must be labelled commercial", fid)
            )

    # Fact dependencies must exist, be confirmed and match the assessment's revision.
    stored_facts = {f.fact_id: f.revision for f in assessment.facts}
    for fact_id in finding.fact_ids:
        fact = evidence.get_fact(fact_id)
        if fact is None or fact_id not in stored_facts:
            out.append(Violation("unresolved_fact_reference", "fact not in evidence", fid, fact_id))
        elif fact.revision != stored_facts[fact_id]:
            out.append(Violation("fact_revision_mismatch", "fact revision differs", fid, fact_id))
        elif not fact.confirmed:
            out.append(Violation("unconfirmed_fact", "fact is not confirmed", fid, fact_id))
    return out


# ------------------------------------------------------------------- outcomes


def _relies_on_lawyer_added(finding: Finding) -> bool:
    return any(isinstance(c, LawyerAddedCitation) for c in finding.legal_refs)


def _is_supporting(finding: Finding, issue: ResearchIssue) -> bool:
    if issue.requires_legal_evidence:
        return finding.claim_kind in ("legal_rule", "application")
    return finding.claim_kind != "commercial_suggestion"


def worst_issue_outcome(outcomes: Iterable[IssueOutcome]) -> IssueOutcome:
    present = set(outcomes)
    for candidate in ISSUE_PRECEDENCE:
        if candidate in present:
            return candidate
    return "answer"


def compute_top_outcome(
    issue_outcomes: dict[str, IssueOutcome], access_blocked: bool
) -> ReleaseOutcome:
    if access_blocked:
        return "blocked"
    if not issue_outcomes:
        return "evidence_gap"
    values = list(issue_outcomes.values())
    answered = [o for o in values if o == "answer"]
    if len(answered) == len(values):
        return "answer"
    if answered:
        return "answer_partial"
    return worst_issue_outcome(values)


@dataclass(frozen=True)
class ValidationResult:
    assessment: Assessment
    violations: tuple[Violation, ...]
    removed_finding_ids: tuple[str, ...]
    declared_outcome_mismatch: bool
    review_valid: bool

    @property
    def ok(self) -> bool:
        return not self.violations and not self.declared_outcome_mismatch


def _review_valid(assessment: Assessment, now: datetime) -> bool:
    review = assessment.review
    if review is None:
        return False
    return (
        review.content_hash == assessment_content_hash(assessment)
        and review.expires_at > now
        and review.approved_at <= now
    )


def validate_and_recompute(
    assessment: Assessment,
    evidence: EvidenceFacts,
    *,
    now: datetime,
    withheld_finding_ids: Iterable[str] = (),
    caller_removals: Mapping[str, str] | None = None,
) -> ValidationResult:
    """Validate every reference, then recompute coverage, summary, options and
    outcome from surviving findings. A lawyer review NEVER adds evidence support:
    it is consulted only for the lawyer_review gate, never for citation checks."""
    violations: list[Violation] = []
    review_ok = _review_valid(assessment, now)
    if assessment.review is not None and not review_ok:
        violations.append(
            Violation("review_not_valid", "review hash mismatch, expired or not yet approved")
        )
    if assessment.attribution == "human_reviewed_exact" and not review_ok:
        violations.append(Violation("attribution_unsupported", "no valid exact review"))
    if assessment.attribution == "human_authored" and (
        assessment.review is None or assessment.review.attribution != "human_authored"
    ):
        violations.append(Violation("attribution_unsupported", "no human-authored record"))

    by_id = {f.id: f for f in assessment.findings}
    if len(by_id) != len(assessment.findings):
        violations.append(Violation("duplicate_finding_id", "finding ids must be unique"))
    issue_by_id = {i.id: i for i in assessment.issues}
    if len(issue_by_id) != len(assessment.issues):
        violations.append(Violation("duplicate_issue_id", "issue ids must be unique"))

    removed: dict[str, list[Violation]] = {}
    # Findings kept without the citations that failed the support check (R3.3).
    narrowed: dict[str, Finding] = {}
    citation_drops: list[Violation] = []
    for fid in withheld_finding_ids:
        if fid in by_id:
            removed[fid] = [Violation("withheld", "withheld by caller", fid)]
    # A rule the caller checked that this module can't see, such as a claim that a
    # document lacks a clause when the whole document wasn't read. Code only.
    for fid, code in (caller_removals or {}).items():
        if fid in by_id and fid not in removed:
            removed[fid] = [Violation(code, "removed by the caller's check", fid)]
    for f in assessment.findings:
        if f.id in removed:
            continue
        if f.issue_id not in issue_by_id:
            removed[f.id] = [Violation("unknown_issue", "finding issue is not declared", f.id)]
            continue
        stripped, support_drops = _without_unsupported(f, assessment, evidence, now)
        found = check_finding(stripped, assessment, evidence, now)
        if found:
            removed[f.id] = support_drops + found
        elif support_drops:
            citation_drops.extend(support_drops)
            narrowed[f.id] = stripped
        for dep in f.depends_on_findings:
            if dep not in by_id:
                removed.setdefault(f.id, []).append(
                    Violation("unresolved_finding_dependency", "unknown dependency", f.id, dep)
                )

    if narrowed:
        assessment = assessment.model_copy(update={"findings": [
            narrowed.get(f.id, f) for f in assessment.findings]})
        violations.extend(citation_drops)

    issue_outcomes: dict[str, IssueOutcome] = {}
    issue_reasons: dict[str, list[str]] = {}
    survivors: dict[str, list[Finding]] = {}

    while True:
        survivors = {i.id: [] for i in assessment.issues}
        for f in assessment.findings:
            if f.id not in removed and f.issue_id in survivors:
                survivors[f.issue_id].append(f)
        issue_outcomes, issue_reasons = _issue_outcomes(
            assessment, survivors, review_ok and not removed
        )
        newly: dict[str, list[Violation]] = {}
        unresolved_whole = any(o != "answer" for o in issue_outcomes.values())
        for f in assessment.findings:
            if f.id in removed or f.issue_id not in issue_by_id:
                continue
            if any(d in removed for d in f.depends_on_findings):
                newly[f.id] = [Violation("dependency_removed", "supporting finding removed", f.id)]
            elif any(
                issue_outcomes.get(d, "evidence_gap") != "answer" for d in f.unresolved_dependencies
            ):
                newly[f.id] = [Violation("depends_on_held_issue", "depends on held issue", f.id)]
            elif unresolved_whole and any(has_clearance_language(t) for t in _finding_texts(f)):
                newly[f.id] = [
                    Violation("whole_contract_clearance_language", "implies clearance", f.id)
                ]
        if not newly:
            break
        removed.update(newly)

    for vs in removed.values():
        violations.extend(vs)

    access_blocked = assessment.access_blocked_reason is not None
    top = compute_top_outcome(issue_outcomes, access_blocked)
    if not assessment.issues:
        violations.append(Violation("no_issues", "an assessment without issues cannot be answered"))
    if top == "answer" and not any(survivors.values()):
        top = "evidence_gap"

    if top == "answer_partial":
        # A partial release carries only findings of answered issues; held issues
        # never leak conclusions (docs/11 s2: independent-standing rule).
        survivors = {
            i: (fs if issue_outcomes[i] == "answer" else []) for i, fs in survivors.items()
        }
    survivor_ids = {f.id for fs in survivors.values() for f in fs}
    unanswered = [
        UnansweredIssue(issue_id=i, outcome=o, reasons=sorted(set(issue_reasons.get(i, []))))
        for i, o in issue_outcomes.items()
        if o != "answer"
    ]
    coverage = [
        IssueCoverage(
            issue_id=i.id,
            outcome=issue_outcomes[i.id],
            reason_codes=sorted(set(issue_reasons.get(i.id, []))),
            finding_ids=[f.id for f in survivors[i.id]],
        )
        for i in assessment.issues
    ]

    summary = _recompute_summary(assessment.summary, survivor_ids, removed, top, unanswered)
    options = [o for o in assessment.options if all(fid in survivor_ids for fid in o.finding_ids)]
    if len(options) != len(assessment.options):
        kept = {o.id for o in options}
        for o in assessment.options:
            if o.id not in kept:
                violations.append(
                    Violation(
                        "option_support_removed", "option lost its supporting finding", ref=o.id
                    )
                )
    if unanswered:
        for o in options:
            if has_clearance_language(o.text):
                violations.append(
                    Violation(
                        "whole_contract_clearance_language", "option implies clearance", ref=o.id
                    )
                )
        options = [o for o in options if not has_clearance_language(o.text)]

    limits = list(assessment.limits)
    for fid in sorted(removed):
        line = f"Withheld finding {fid}"
        if line not in limits:
            limits.append(line)

    kept_findings = [f for f in assessment.findings if f.id in survivor_ids]
    kept_findings = [
        f.model_copy(update={"outcome": "answer"}) if f.outcome != "answer" else f
        for f in kept_findings
    ]
    review = assessment.review if review_ok and not removed else None
    attribution = assessment.attribution
    if review is None and attribution == "human_reviewed_exact":
        attribution = "automated_under_policy"
    if review is None and attribution == "human_authored" and assessment.review is None:
        attribution = "automated_under_policy"

    recomputed = assessment.model_copy(
        update={
            "findings": kept_findings,
            "coverage": coverage,
            "unanswered_issues": unanswered,
            "outcome": top,
            "summary": summary,
            "options": options,
            "limits": limits,
            "review": review,
            "attribution": attribution,
        }
    )
    mismatch = (
        assessment.outcome != top
        or _norm_cov(assessment.coverage) != _norm_cov(coverage)
        or _norm_un(assessment.unanswered_issues) != _norm_un(unanswered)
    )
    return ValidationResult(
        assessment=recomputed,
        violations=tuple(violations),
        removed_finding_ids=tuple(sorted(removed)),
        declared_outcome_mismatch=mismatch,
        review_valid=review_ok and review is not None,
    )


def _norm_cov(cov: list[IssueCoverage]) -> list[tuple[str, str, tuple[str, ...]]]:
    return sorted((c.issue_id, c.outcome, tuple(sorted(c.finding_ids))) for c in cov)


def _norm_un(un: list[UnansweredIssue]) -> list[tuple[str, str]]:
    return sorted((u.issue_id, u.outcome) for u in un)


def _finding_texts(f: Finding) -> list[str]:
    return [t for t in (f.statement, f.recommendation, f.rationale, f.impact) if t]


def _issue_outcomes(
    assessment: Assessment,
    survivors: dict[str, list[Finding]],
    review_ok: bool,
) -> tuple[dict[str, IssueOutcome], dict[str, list[str]]]:
    outcomes: dict[str, IssueOutcome] = {}
    reasons: dict[str, list[str]] = {}
    for issue in assessment.issues:
        rs: list[str] = []
        fs = survivors.get(issue.id, [])
        outcome: IssueOutcome
        if issue.blocked_reason:
            outcome = "blocked"
            rs.append("blocked")
        elif issue.pending_question_ids:
            outcome = "ask_user"
            rs.append("pending_user_input")
        elif issue.dependency_wait:
            outcome = "wait_dependency"
            rs.append("dependency_wait")
        elif not any(_is_supporting(f, issue) for f in fs):
            outcome = "evidence_gap"
            rs.append("no_supported_finding")
        else:
            needs_review = (
                issue.review_required
                or any(f.review_required for f in fs)
                or any(_relies_on_lawyer_added(f) for f in fs)
            )
            if needs_review and not review_ok:
                outcome = "lawyer_review"
                rs.append("exact_review_required")
            else:
                outcome = "answer"
        outcomes[issue.id] = outcome
        reasons[issue.id] = rs
    return outcomes, reasons


def _recompute_summary(
    summary: Summary,
    survivor_ids: set[str],
    removed: dict[str, list[Violation]],
    top: ReleaseOutcome,
    unanswered: list[UnansweredIssue],
) -> Summary:
    lost = [fid for fid in summary.finding_ids if fid not in survivor_ids]
    unresolved = top != "answer"
    if summary.status == "withheld":
        return summary
    if lost or (unresolved and has_clearance_language(summary.text)):
        if unanswered:
            ids = ", ".join(u.issue_id for u in unanswered)
            text = f"Summary withheld: unresolved issues remain ({ids})."
        else:
            text = "Summary withheld: supporting findings were removed."
        return Summary(text=text, finding_ids=[], status="withheld")
    if unresolved and not unanswered and removed:
        return Summary(
            text="Summary withheld: supporting findings were removed.",
            finding_ids=[],
            status="withheld",
        )
    return summary


def quote_hash(quote: str) -> str:
    return sha256_hex(quote)
