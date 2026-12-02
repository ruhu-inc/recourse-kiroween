"""Typed, honest replies for the seven release outcomes (docs/10 s5).

Deterministic text only: no model writes the user-facing explanation of what was
searched or why nothing was answered. Nothing here contains evidence text unless
the outcome released it, and no private matter text ever appears in a reply.
"""
from __future__ import annotations

from typing import Any

from app.legal.assessment.models import Assessment
from app.models.research import ResearchIssue, ResearchPlan, ResearchRequestedItem
from app.research import coverage as coverage_mod

SCHEMA = "research-reply-1"

_GAP_WORDS = {
    "jurisdiction_not_in_corpus": "the legal corpus has no records for this jurisdiction",
    "no_published_text": "the legal corpus has records for this jurisdiction but no published "
                         "searchable text yet",
    "unsupported_scope": "the legal corpus has no searchable text in this scope",
    "no_result": "searches returned no relevant text",
    "degraded_no_evidence": "the search service was degraded and returned no evidence",
    "no_usable_text": "the results contained no text that can be cited",
    "no_safe_query": "no search wording could be formed without exposing private details",
    "budget_exhausted": "the research budget ran out before adequate support was found",
    "deadline_exceeded": "the research deadline passed before adequate support was found",
    "phrasings_exhausted": "all prepared search wordings were tried without adequate support",
    "evidence_withdrawn": "the evidence found was withdrawn before release",
    "newer_version_available": "the evidence found has a newer version that must be reassessed",
    "support_unchecked": "claim support could not be verified within the run limits",
    "not_applicable": "it doesn't arise on the facts confirmed or the documents given",
}


def gap_words(reason: str | None) -> str:
    return _GAP_WORDS.get(reason or "", "no adequate supporting evidence was found")


def _searched(plan: ResearchPlan, issues: list[ResearchIssue]) -> dict[str, Any]:
    usage = plan.usage or {}
    return {
        "jurisdiction": plan.jurisdiction,
        "as_of": plan.as_of.isoformat() if plan.as_of else None,
        "as_of_omitted": plan.as_of_omitted,
        "issues": len(issues),
        "queries": int(usage.get("queries", 0)),
        "reformulations": int(usage.get("reformulations", 0)),
    }


def _where(plan: ResearchPlan) -> str:
    date_part = (f" as of {plan.as_of.isoformat()}" if plan.as_of
                 else " (no date was fixed for this search)")
    return f"{plan.jurisdiction or 'the selected jurisdiction'}{date_part}"


def _message(
    outcome: str, plan: ResearchPlan, issues: list[ResearchIssue], assessment: Assessment | None,
    *, reasons: list[str], unanswered_items: int = 0,
) -> str:
    searched = _searched(plan, issues)
    looked = (f"I ran {searched['queries']} minimised search"
              f"{'' if searched['queries'] == 1 else 'es'} for {len(issues)} issue"
              f"{'' if len(issues) == 1 else 's'} in {_where(plan)}.")
    if outcome == "ask_user":
        names = {"jurisdiction": "which jurisdiction applies", "as_of": "which date to research",
                 "reading_confirmation": "which version of your document to rely on"}
        asked = ", ".join(names.get(r, r) for r in reasons) or "a missing detail"
        return (f"Before I search the legal corpus I need to know {asked}. "
                "I have not searched anything yet.")
    if outcome == "wait_dependency":
        return (f"{looked} The legal research service could not be reached reliably, so I "
                "saved my progress and will continue automatically. I will not give current "
                "legal advice from unchecked material in the meantime.")
    if outcome == "blocked":
        return ("I could not run legal research because the research service is not "
                "available to this account or is not configured. This says nothing about "
                "whether relevant law exists.")
    if outcome == "evidence_gap":
        why = sorted({gap_words(i.completion_reason) for i in issues
                      if i.state in ("evidence_gap", "stale")}) or [gap_words(None)]
        return (f"{looked} I cannot tell you what the law says yet: {'; '.join(why)}. "
                "This is not a finding that no law applies. I will not answer from memory. "
                "I can recheck automatically when the corpus publishes more text, or you "
                "can ask for a lawyer.")
    if outcome == "lawyer_review":
        return (f"{looked} Supported sources were found, but this question calls for "
                "fact-specific advice or a recommendation, which needs a lawyer's review "
                "before it can be released. Nothing has been sent to anyone.")
    if outcome == "answer_partial":
        # Unanswered issues, or, when only a requested item lowered the answer
        # (research-quality R1.4), the parts of the question left unanswered.
        n = len(assessment.unanswered_issues) if assessment else 0
        what = "issue(s)" if n else "part(s) of your question"
        n = n or unanswered_items
        return (f"{looked} Part of the question is supported by cited sources. {n} "
                f"{what} remain unanswered and are listed below; the supported part is not "
                "a clearance of the whole matter.")
    return (f"{looked} The answer below is limited to what the cited sources support "
            "as of the stated date.")


def _finding_payload(f: Any) -> dict[str, Any]:
    return {
        "id": f.id, "issue_id": f.issue_id, "claim_kind": f.claim_kind,
        "statement": f.statement, "conditions": f.conditions, "assumptions": f.assumptions,
        "legal_citations": [{
            "anchor_id": c.anchor_id, "source_id": c.source_id, "version_id": c.version_id,
            "quote": c.quote, "byte_start": c.byte_start, "byte_end": c.byte_end,
            "currentness": c.currentness, "binds": c.binds,
            "checked_at": c.checked_at.isoformat() if c.checked_at else None,
        } for c in f.legal_refs if c.provider == "open_alvary"],
        "document_citations": [{
            "anchor_id": d.anchor_id, "locator": d.locator, "quote": d.quote,
        } for d in f.document_refs],
    }


def build_reply(
    outcome: str, *, plan: ResearchPlan, issues: list[ResearchIssue],
    assessment: Assessment | None = None, assessment_row_id: str | None = None,
    reasons: list[str] | None = None, release_decision: dict[str, Any] | None = None,
    wait_until: str | None = None,
    requested_items: list[ResearchRequestedItem] | None = None,
) -> dict[str, Any]:
    reasons = reasons or []
    items = requested_items or []
    unasked_keys = {i.key for i in issues if i.origin == "unasked"}
    unanswered_lines = coverage_mod.unanswered_item_lines(items, jurisdiction=plan.jurisdiction)
    message = _message(outcome, plan, issues, assessment, reasons=reasons,
                       unanswered_items=len(unanswered_lines))
    if unanswered_lines:
        message = message + "\n\n" + "\n".join(unanswered_lines)
    reply: dict[str, Any] = {
        "type": "legal_assessment_reply", "schema": SCHEMA, "outcome": outcome,
        "plan_id": plan.id, "assessment_id": assessment_row_id,
        "message": message,
        "searched": _searched(plan, issues),
        "issues": [{"id": i.key, "origin": i.origin, "state": i.state,
                    "completion_reason": i.completion_reason,
                    "rejected_phrasings": len(i.rejected_codes or [])} for i in issues],
        "requested_items": [{
            "key": it.key, "text": it.text, "issue_keys": list(it.issue_keys or []),
            "disposition": it.disposition, "reason": it.reason, "refused": it.refused,
        } for it in items],
        "unanswered_items": unanswered_lines,
        "also_worth_knowing": [],
        "reasons": reasons, "findings": [], "unanswered": [], "questions": [], "limits": [],
        "is_legal_authority": False, "wait_until": wait_until,
        "release_decision": release_decision or {},
    }
    if assessment is None:
        return reply
    reply["limits"] = list(assessment.limits)
    # Requirement 2.4: unanswered unasked issues are dropped without comment.
    reply["unanswered"] = [
        u.model_dump(mode="json") for u in assessment.unanswered_issues
        if u.issue_id not in unasked_keys
    ]
    reply["questions"] = [q.model_dump(mode="json") for q in assessment.questions]
    if outcome in ("answer", "answer_partial"):
        # Only released outcomes carry findings; held outcomes never leak conclusions.
        reply["is_legal_authority"] = True
        reply["summary"] = assessment.summary.model_dump(mode="json")
        reply["attribution"] = assessment.attribution
        reply["assessed_on"] = assessment.freshness.assessed_at.isoformat()
        reply["evidence_checked_at"] = (
            assessment.freshness.evidence_checked_at.isoformat()
            if assessment.freshness.evidence_checked_at else None)
        main_findings: list[dict[str, Any]] = []
        extra_findings: list[dict[str, Any]] = []
        for f in assessment.findings:
            rendered = _finding_payload(f)
            if f.issue_id in unasked_keys:
                extra_findings.append(rendered)
            else:
                main_findings.append(rendered)
        reply["findings"] = main_findings
        reply["also_worth_knowing"] = extra_findings
        if extra_findings:
            reply["also_worth_knowing_heading"] = "Also worth knowing"
            reply["message"] = (
                reply["message"]
                + "\n\nAlso worth knowing:\n"
                + "\n".join(f"- {ef['statement']}" for ef in extra_findings)
            )
    return reply
