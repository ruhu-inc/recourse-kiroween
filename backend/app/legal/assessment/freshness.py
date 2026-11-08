"""Freshness / invalidation propagation (docs/10 s2, s8; docs/11 s6). Pure.

Given dependency change events, compute which findings, options, summary and
issue coverage become stale and the required action. A lawyer review record is
never evidence: any stale dependency invalidates the review rather than being
covered by it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from app.legal.assessment.models import (
    Assessment,
    Finding,
    LawyerAddedCitation,
    OpenAlvaryCitation,
)

EventKind = Literal[
    "source_withdrawn",
    "newer_version",
    "span_mismatch",
    "document_version_superseded",
    "fact_corrected",
    "policy_revoked",
]
RequiredAction = Literal[
    "purge_and_recompute_evidence_gap",
    "reject_citation_refetch_revalidate",
    "fetch_replacement_and_reassess",
    "reextract_and_reassess_reading",
    "reconfirm_fact_and_reassess",
    "stop_and_reassess_under_policy",
]

ACTION_FOR_EVENT: dict[EventKind, RequiredAction] = {
    "source_withdrawn": "purge_and_recompute_evidence_gap",
    "span_mismatch": "reject_citation_refetch_revalidate",
    "newer_version": "fetch_replacement_and_reassess",
    "document_version_superseded": "reextract_and_reassess_reading",
    "fact_corrected": "reconfirm_fact_and_reassess",
    "policy_revoked": "stop_and_reassess_under_policy",
}
# Most restrictive first; used to pick the overall action.
ACTION_SEVERITY: tuple[RequiredAction, ...] = (
    "stop_and_reassess_under_policy",
    "purge_and_recompute_evidence_gap",
    "reject_citation_refetch_revalidate",
    "reextract_and_reassess_reading",
    "fetch_replacement_and_reassess",
    "reconfirm_fact_and_reassess",
)


@dataclass(frozen=True)
class DependencyEvent:
    kind: EventKind
    ref_id: str  # anchor/source/version/expression, document/reading, fact or policy id
    # newer_version only: identical words never preserve applicability/approval.
    same_words: bool | None = None


@dataclass(frozen=True)
class StaleReason:
    event_kind: EventKind
    ref_id: str
    action: RequiredAction
    via_finding: str | None = None


@dataclass(frozen=True)
class StalenessReport:
    stale_findings: dict[str, list[StaleReason]] = field(default_factory=dict)
    stale_option_ids: tuple[str, ...] = ()
    summary_stale: bool = False
    stale_issue_ids: tuple[str, ...] = ()
    review_invalidated: bool = False
    required_actions: tuple[RequiredAction, ...] = ()
    stop_pending_actions: bool = False

    @property
    def any_stale(self) -> bool:
        return bool(self.stale_findings) or self.summary_stale or self.review_invalidated

    @property
    def overall_action(self) -> RequiredAction | None:
        for action in ACTION_SEVERITY:
            if action in self.required_actions:
                return action
        return None


def _finding_ref_ids(finding: Finding) -> dict[str, set[str]]:
    legal: set[str] = set()
    for c in finding.legal_refs:
        if isinstance(c, OpenAlvaryCitation):
            legal.update({c.anchor_id, c.source_id, c.version_id})
            if c.expression_id:
                legal.add(c.expression_id)
        elif isinstance(c, LawyerAddedCitation):
            legal.update({c.anchor_id, c.source_id, c.version_id, c.verification_receipt_id})
    docs: set[str] = set()
    for d in finding.document_refs:
        docs.update(
            {
                d.anchor_id,
                d.document_version.id,
                d.extraction_version.id,
                d.reading_version_id,
                d.reading_hash,
            }
        )
        if d.contract_set_ref:
            docs.add(d.contract_set_ref)
    return {"legal": legal, "docs": docs, "facts": set(finding.fact_ids)}


def _event_hits(event: DependencyEvent, finding: Finding, assessment: Assessment) -> bool:
    refs = _finding_ref_ids(finding)
    if event.kind in ("source_withdrawn", "newer_version", "span_mismatch"):
        return event.ref_id in refs["legal"]
    if event.kind == "document_version_superseded":
        return event.ref_id in refs["docs"]
    if event.kind == "fact_corrected":
        return event.ref_id in refs["facts"]
    # policy_revoked: the policy or admission receipt governs the whole assessment.
    return event.ref_id in {assessment.advisory_policy_version, assessment.admission_receipt_ref}


def propagate_staleness(
    assessment: Assessment, events: Iterable[DependencyEvent]
) -> StalenessReport:
    events = list(events)
    stale: dict[str, list[StaleReason]] = {}
    by_id = {f.id: f for f in assessment.findings}

    for f in assessment.findings:
        for e in events:
            if _event_hits(e, f, assessment):
                stale.setdefault(f.id, []).append(
                    StaleReason(e.kind, e.ref_id, ACTION_FOR_EVENT[e.kind])
                )

    # Transitive: findings standing on stale findings (fixpoint).
    changed = True
    while changed:
        changed = False
        for f in assessment.findings:
            if f.id in stale:
                continue
            for dep in f.depends_on_findings:
                if dep in stale and dep in by_id:
                    first = stale[dep][0]
                    stale[f.id] = [
                        StaleReason(first.event_kind, first.ref_id, first.action, via_finding=dep)
                    ]
                    changed = True
                    break

    stale_options = tuple(
        o.id for o in assessment.options if any(fid in stale for fid in o.finding_ids)
    )
    summary_stale = any(fid in stale for fid in assessment.summary.finding_ids)
    policy_revoked = any(e.kind == "policy_revoked" and _policy_hit(e, assessment) for e in events)
    stale_issues = sorted({by_id[fid].issue_id for fid in stale})
    actions = {r.action for rs in stale.values() for r in rs}
    if policy_revoked:
        actions.add("stop_and_reassess_under_policy")
    # Any stale dependency or revoked policy voids the exact-review approval; a
    # review is never evidence and cannot keep a stale conclusion alive.
    review_invalidated = assessment.review is not None and (bool(stale) or policy_revoked)
    return StalenessReport(
        stale_findings=stale,
        stale_option_ids=stale_options,
        summary_stale=summary_stale or (policy_revoked and bool(assessment.findings)),
        stale_issue_ids=tuple(stale_issues),
        review_invalidated=review_invalidated,
        required_actions=tuple(a for a in ACTION_SEVERITY if a in actions),
        stop_pending_actions=policy_revoked
        or any(r.event_kind != "fact_corrected" for rs in stale.values() for r in rs),
    )


def _policy_hit(event: DependencyEvent, assessment: Assessment) -> bool:
    return event.ref_id in {assessment.advisory_policy_version, assessment.admission_receipt_ref}
