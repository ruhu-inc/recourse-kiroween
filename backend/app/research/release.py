"""Recheck a STORED assessment immediately before it is (re)released or acted on:
after a human wait, before an approved dispatch, or on operator request.

It calls /currentness for the cited units, then re-runs the validators on the stored
assessment. It can only keep or reduce support: a withdrawn, changed or mismatched
unit removes the findings that cite it and the outcome is recomputed (usually to
`evidence_gap`). It never drafts new text.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.legal.open_alvary import OpenAlvaryClient
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.research import (
    assessing,
    coverage,
    document_reading,
    inputs,
    ledger,
    reply,
    retrieval,
    service,
    specifics,
    support,
)
from app.research.assessing import load_assessment
from app.research.retrieval import AccessBlocked, WaitRequired


async def recheck_assessment(
    session: AsyncSession, client: OpenAlvaryClient, row: LegalAssessmentRevision, *,
    settings: Settings, now: datetime,
) -> dict[str, Any]:
    """Returns {"outcome", "changed", "wait_until"}; commits. A retryable failure
    leaves the stored assessment untouched and reports a wait: unchecked evidence
    is never re-released as current."""
    plan = await session.get(ResearchPlan, row.plan_id, populate_existing=True)
    assert plan is not None
    stored = load_assessment(row.payload)
    snapshots = await ledger.snapshots_for_plan(session, plan.id)
    cited = set(assessing.cited_anchor_ids(stored))
    try:
        await retrieval.check_snapshots(
            session, client, plan, [s for s in snapshots if s.anchor_id in cited],
            run_number=plan.run_number, now=now, settings=settings)
    except WaitRequired as wait:
        await session.commit()
        return {"outcome": row.outcome, "changed": False, "wait_until": wait.until.isoformat(),
                "wait_code": wait.code}
    except AccessBlocked as blocked:
        await session.commit()
        return {"outcome": row.outcome, "changed": False, "blocked": blocked.code}
    snapshots = await ledger.snapshots_for_plan(session, plan.id)
    facts = await inputs.confirmed_facts(session, plan.matter_id)
    doc_ctx = await inputs.document_context(
        session, owner_user_id=plan.owner_user_id, matter_id=plan.matter_id,
        reading_ids=list(plan.reading_version_ids or []),
        whole=settings.research_whole_document_enabled)
    fully_read: bool | None = None
    if doc_ctx.reading_refs:
        fully_read = (await document_reading.stored_complete(session, plan)
                      if doc_ctx.whole else doc_ctx.complete)
    support_map = None
    if settings.research_claim_support_enabled:
        # Only stored `supported` verdicts for the current passages count (R3.8).
        support_map = await support.stored_support_map(
            session, plan_id=plan.id, assessment=stored, snapshots=snapshots, doc_ctx=doc_ctx)
    evidence = ledger.evidence_set(
        snapshots, doc_ctx.facts, assessing.fact_list(facts), support=support_map)
    issues = await service.plan_issues(session, plan.id)
    requested_items = await service.plan_requested_items(session, plan.id)
    bound = (row.validation or {}).get("release_decision", {}).get("admission_decision_id")
    result, decision = await assessing.validate_with_admission(
        session, stored, evidence, plan=plan, issues=issues, snapshots=snapshots,
        facts=facts, now=now, settings=settings, bound_decision_id=bound, recheck=True,
        documents_fully_read=fully_read)
    # The same coverage rules as the run (R1.4, R2.4), or a recheck would undo them.
    result = coverage.settle(
        result, decision, issues, requested_items,
        confirmed_fact_ids={f.id for f in facts},
        document_anchor_ids={d.anchor_id for d in doc_ctx.facts})
    previous = row.outcome
    payload = reply.build_reply(
        result.assessment.outcome, plan=plan, issues=issues, assessment=result.assessment,
        assessment_row_id=row.id, release_decision=decision, requested_items=requested_items)
    row.outcome = result.assessment.outcome
    row.payload = result.assessment.model_dump(mode="json")
    row.content_hash = result.assessment.content_hash()
    row.reply = payload
    row.last_checked_at = now
    validation: dict[str, Any] = {
        "violations": [{"code": v.code, "finding_id": v.finding_id, "ref": v.ref}
                       for v in result.violations],
        "removed_finding_ids": list(result.removed_finding_ids), "release_decision": decision}
    # Reviewer-only flags (R7.2), recomputed for the findings that survived.
    unverified = specifics.check_assessment(
        result.assessment, snapshots=snapshots, facts=facts, doc_ctx=doc_ctx)
    if unverified:
        validation["unverified_specifics"] = unverified
    if support_map is not None:
        validation["claim_support"] = (
            "satisfied" if await support.claim_support_satisfied(
                session, plan_id=plan.id, assessment=result.assessment, snapshots=snapshots,
                doc_ctx=doc_ctx) else "not_satisfied")
    row.validation = validation
    if result.assessment.outcome not in ("answer", "answer_partial"):
        row.released_at = None
    await session.commit()
    return {"outcome": row.outcome, "changed": row.outcome != previous, "wait_until": None}
