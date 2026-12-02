"""Requested-item coverage, dispositions and unasked-issue handling
(.kiro/drafts/research-quality Requirements 1 & 2).

Pure application logic (no I/O): the model never sets item dispositions or the
top-level outcome. Every requested item ends with an explicit disposition,
`not_applicable` requires a confirmed fact or document anchor, unanswered
unasked issues are dropped without lowering `answer`, and any unanswered
requested item lowers `answer` to `answer_partial`.
"""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import Any

from app.legal.assessment.models import Assessment, IssueOutcome, ReleaseOutcome
from app.legal.assessment.validators import ValidationResult
from app.models.research import EvidenceSnapshot, ResearchIssue, ResearchRequestedItem
from app.research.ledger import issue_ids_of

# Worst-first precedence for combining multiple issues mapped to one requested item.
DISPOSITION_PRECEDENCE: tuple[str, ...] = (
    "out_of_scope",
    "ask_user",
    "evidence_gap",
    "lawyer_review",
    "not_applicable",
    "answered",
)


@dataclass(frozen=True)
class ItemDisposition:
    key: str
    text: str
    issue_keys: tuple[str, ...]
    disposition: str
    reason: str | None
    refused: bool


@dataclass(frozen=True)
class UncoveredItem:
    """A requested item with no surviving finding although its issues have active evidence."""

    item_key: str
    text: str
    issue_keys: tuple[str, ...]


def _issue_disposition(
    issue: ResearchIssue,
    outcome: IssueOutcome | None,
    coverage_reasons: list[str],
    *,
    confirmed_fact_ids: Collection[str] | None,
    document_anchor_ids: Collection[str] | None,
) -> tuple[str, str | None]:
    # Requirement 1.6: not_applicable MUST name a confirmed fact or document anchor.
    if issue.completion_reason == "not_applicable":
        valid_facts = (
            [fid for fid in (issue.fact_ids or []) if fid in confirmed_fact_ids]
            if confirmed_fact_ids is not None
            else list(issue.fact_ids or [])
        )
        valid_anchors = (
            [aid for aid in (issue.document_anchor_ids or []) if aid in document_anchor_ids]
            if document_anchor_ids is not None
            else list(issue.document_anchor_ids or [])
        )
        if valid_facts:
            return "not_applicable", f"fact:{valid_facts[0]}"
        if valid_anchors:
            return "not_applicable", f"anchor:{valid_anchors[0]}"
        return "ask_user", "missing_fact_for_not_applicable"

    effective = outcome
    if effective is None:
        state_map: dict[str, IssueOutcome] = {
            "blocked": "blocked",
            "ask_user": "ask_user",
            "wait_dependency": "wait_dependency",
            "evidence_gap": "evidence_gap",
            "stale": "evidence_gap",
            "pending": "evidence_gap",
            "retrieved": "evidence_gap",
        }
        effective = state_map.get(issue.state, "evidence_gap")

    if effective == "answer":
        return "answered", None
    if effective == "lawyer_review":
        return "lawyer_review", "exact_review_required"
    if effective == "ask_user":
        return "ask_user", issue.completion_reason or "pending_user_input"
    if effective == "blocked":
        return "out_of_scope", issue.completion_reason or "blocked"
    # evidence_gap or wait_dependency
    reason = issue.completion_reason or (coverage_reasons[0] if coverage_reasons else None)
    return "evidence_gap", reason


def _worst_disposition(pairs: list[tuple[str, str | None]]) -> tuple[str, str | None]:
    rank = {d: i for i, d in enumerate(DISPOSITION_PRECEDENCE)}
    best = min(pairs, key=lambda p: rank.get(p[0], len(DISPOSITION_PRECEDENCE)))
    return best


def dispositions(
    assessment: Assessment | None,
    issues: list[ResearchIssue],
    items: list[ResearchRequestedItem],
    *,
    confirmed_fact_ids: Collection[str] | None = None,
    document_anchor_ids: Collection[str] | None = None,
) -> list[ItemDisposition]:
    """Compute and update dispositions for every requested item (R1.3, R1.6)."""
    issue_by_key = {i.key: i for i in issues}
    cov_by_key = {c.issue_id: c for c in (assessment.coverage if assessment else [])}
    out: list[ItemDisposition] = []

    for item in items:
        disp: str
        reason: str | None
        if item.refused:
            disp, reason = "out_of_scope", item.reason or "instruction_refused"
        elif not item.issue_keys:
            disp, reason = "out_of_scope", item.reason or "issue_limit"
        else:
            pairs: list[tuple[str, str | None]] = []
            for key in item.issue_keys:
                issue = issue_by_key.get(key)
                if issue is None:
                    pairs.append(("out_of_scope", "issue_limit"))
                    continue
                cov = cov_by_key.get(key)
                pairs.append(_issue_disposition(
                    issue,
                    cov.outcome if cov is not None else None,
                    list(cov.reason_codes) if cov is not None else [],
                    confirmed_fact_ids=confirmed_fact_ids,
                    document_anchor_ids=document_anchor_ids,
                ))
            disp, reason = _worst_disposition(pairs)
        item.disposition = disp
        item.reason = reason
        out.append(ItemDisposition(
            key=item.key,
            text=item.text,
            issue_keys=tuple(item.issue_keys or ()),
            disposition=disp,
            reason=reason,
            refused=item.refused,
        ))
    return out


def uncovered_with_evidence(
    assessment: Assessment,
    issues: list[ResearchIssue],
    items: list[ResearchRequestedItem],
    snapshots: list[EvidenceSnapshot],
) -> list[UncoveredItem]:
    """Requested items with no surviving finding although their issues retrieved
    active evidence (R4.4). These are eligible for a repair round."""
    issue_by_key = {i.key: i for i in issues}
    active_issue_ids = {i for s in snapshots if s.state == "active" for i in issue_ids_of(s)}
    outcome_by_key = {c.issue_id: c.outcome for c in assessment.coverage}
    # An issue with a surviving finding is covered. So is one with any outcome other
    # than a gap: a partial release strips the findings of an issue held for a
    # lawyer's review or waiting on the person, and repairing it would only add
    # duplicates of findings that already passed.
    covered_issue_keys = {f.issue_id for f in assessment.findings} | {
        k for k, o in outcome_by_key.items() if o != "evidence_gap"}
    out: list[UncoveredItem] = []

    for item in items:
        if item.refused or not item.issue_keys:
            continue
        if any(k in covered_issue_keys for k in item.issue_keys):
            continue
        with_ev = [
            k for k in item.issue_keys
            if (iss := issue_by_key.get(k)) is not None and iss.id in active_issue_ids
            and iss.completion_reason != "not_applicable"
        ]
        if with_ev:
            out.append(UncoveredItem(
                item_key=item.key,
                text=item.text,
                issue_keys=tuple(with_ev),
            ))
    return out


def apply_coverage_outcome(
    assessment: Assessment,
    issues: list[ResearchIssue],
    items: list[ResearchRequestedItem],
) -> Assessment:
    """Apply Requirement 1.4 and Requirement 2.4 to a validated Assessment.

    - Unanswered unasked issues are dropped from `unanswered_issues` and never
      prevent the top-level outcome `answer` (R2.4).
    - If any non-refused requested item is not `answered`, top-level `answer`
      is lowered to `answer_partial` (R1.4).
    """
    unasked_keys = {i.key for i in issues if i.origin == "unasked"}
    filtered_unanswered = [
        u for u in assessment.unanswered_issues if u.issue_id not in unasked_keys
    ]

    outcome: ReleaseOutcome = assessment.outcome
    # Requirement 2.4: an unanswered unasked issue must not prevent `answer`.
    if (
        unasked_keys
        and outcome == "answer_partial"
        and not filtered_unanswered
        and any(
            c.outcome == "answer" and c.issue_id not in unasked_keys
            for c in assessment.coverage
        )
    ):
        outcome = "answer"

    # Requirement 1.4: never give `answer` while any non-refused requested item is unanswered.
    non_refused = [it for it in items if not it.refused]
    if outcome == "answer" and any(it.disposition != "answered" for it in non_refused):
        outcome = "answer_partial"

    if outcome == assessment.outcome and len(filtered_unanswered) == len(
        assessment.unanswered_issues
    ):
        return assessment
    return assessment.model_copy(
        update={"outcome": outcome, "unanswered_issues": filtered_unanswered}
    )


def unanswered_item_lines(
    items: list[ResearchRequestedItem],
    *,
    jurisdiction: str | None = None,
) -> list[str]:
    """Plain-word lines for each non-refused requested item that was not answered (R1.5)."""
    from app.research.reply import gap_words

    lines: list[str] = []
    where = f" for {jurisdiction}" if jurisdiction else ""
    for item in items:
        if item.refused or item.disposition == "answered":
            continue
        disp = item.disposition or "evidence_gap"
        if disp == "out_of_scope":
            if item.reason == "issue_limit":
                lines.append(
                    f"Not covered: {item.text}. The plan reached its issue limit."
                )
            else:
                lines.append(
                    f"Not covered: {item.text}. This item is outside the scope of this run."
                )
        elif disp == "not_applicable":
            # The stored reason names the fact or anchor by id, for audit; the
            # reply says where it comes from without exposing ids (R1.5, R1.6).
            source = ("your documents" if (item.reason or "").startswith("anchor:")
                      else "the facts you confirmed")
            lines.append(f"Not applicable: {item.text}. On {source}, this doesn't arise.")
        elif disp == "ask_user":
            lines.append(
                f"Not covered: {item.text}. More information from you is needed before this "
                "can be answered."
            )
        elif disp == "lawyer_review":
            lines.append(
                f"Not covered: {item.text}. This requires a lawyer's review before it can "
                "be released."
            )
        else:
            why = gap_words(item.reason)
            lines.append(f"Not covered: {item.text}. {why.capitalize()}{where}.")
    return lines


def settle(
    result: ValidationResult,
    decision: dict[str, Any],
    issues: list[ResearchIssue],
    items: list[ResearchRequestedItem],
    *,
    confirmed_fact_ids: Collection[str] | None = None,
    document_anchor_ids: Collection[str] | None = None,
) -> ValidationResult:
    """Give every requested item its disposition and apply the outcome rules of
    Requirements 1.4 and 2.4 to a validated result. Run after every validation that
    is released, both at the end of a run and when a stored assessment is checked
    again, so a recheck can't undo them."""
    dispositions(result.assessment, issues, items,
                 confirmed_fact_ids=confirmed_fact_ids, document_anchor_ids=document_anchor_ids)
    adjusted = apply_coverage_outcome(result.assessment, issues, items)
    if adjusted is result.assessment:
        return result
    decision["outcome"] = adjusted.outcome
    return replace(result, assessment=adjusted)
