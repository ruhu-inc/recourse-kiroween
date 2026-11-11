"""Mark stored assessments stale when something they stand on changes.

A released assessment binds the legal sources, document readings and confirmed
facts it used. Source changes arrive through the Open Alvary change feed
(`changes.py`). Changes inside the matter (a corrected fact, a replaced or
deleted document) are made by the user in this application, so the code that
makes the change calls `mark_stale` in the same transaction: an assessment must
not stay "current" after the fact or clause it applied has changed.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.legal.assessment import DependencyEvent, propagate_staleness
from app.legal.assessment.freshness import StalenessReport
from app.models.research import LegalAssessmentRevision, ResearchPlan
from app.research.assessing import load_assessment
from app.services import inquiry_service


async def mark_row(
    session: AsyncSession, row: LegalAssessmentRevision, staleness: StalenessReport | None,
    *, now: datetime, reason: str,
) -> None:
    """Record why this assessment is stale and tell the matter's timeline once.
    `staleness` is None when the stored assessment could not be read."""
    row.state = "stale"
    unreadable = {"marked_at": now.isoformat(), "unreadable": True}
    row.stale_report = unreadable if staleness is None else {
        "marked_at": now.isoformat(),
        "stale_finding_ids": sorted(staleness.stale_findings),
        "stale_issue_ids": list(staleness.stale_issue_ids),
        "summary_stale": staleness.summary_stale,
        "review_invalidated": staleness.review_invalidated,
        "required_actions": list(staleness.required_actions),
        "overall_action": staleness.overall_action,
    }
    plan = await session.get(ResearchPlan, row.plan_id, populate_existing=True)
    if plan is not None and plan.state == "completed":
        plan.state = "stale"
        plan.outcome_reason = reason
        await inquiry_service.add_turn(
            session, inquiry_id=plan.matter_id, owner_user_id=plan.owner_user_id,
            role="event", kind="assessment_stale", text="",
            data={"plan_id": plan.id, "assessment_id": row.id,
                  "action": staleness.overall_action if staleness else None}, commit=False)


async def mark_stale(
    session: AsyncSession, *, matter_id: str, events: list[DependencyEvent], reason: str,
    now: datetime,
) -> int:
    """Mark this matter's current assessments that depend on any of `events`.
    No commit: the caller's transaction makes the change and the marking together."""
    if not events:
        return 0
    rows = (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.matter_id == matter_id,
        LegalAssessmentRevision.state == "current",
    ).with_for_update().execution_options(populate_existing=True))).scalars().all()
    marked = 0
    for row in rows:
        try:
            staleness: StalenessReport | None = propagate_staleness(
                load_assessment(row.payload), events)
        except (ValidationError, ValueError, TypeError):
            # What it depends on cannot be read, so it cannot be shown unaffected.
            staleness = None
        if staleness is not None and not staleness.any_stale:
            continue
        await mark_row(session, row, staleness, now=now, reason=reason)
        marked += 1
    return marked
