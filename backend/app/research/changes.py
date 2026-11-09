"""Open Alvary GET /changes consumption (docs/10 s8, task 5.12).

A callable step, not a loop: one call reads at most `research_changes_max_pages`
pages from the stored resume token, marks affected EvidenceSnapshots stale or
withdrawn (withdrawn text is purged), propagates through
`freshness.propagate_staleness` to the stored assessments that cite them, and saves
the new resume token in the SAME transaction as the marks, so a crash re-reads the
page instead of losing it. The token is stored per deployment.

The event schema is unverified (`ChangeEvent` allows extras), so classification is
conservative: anything that is not clearly a withdrawal or a feed reset is treated
as a possible newer version, which only ever causes a recheck.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.legal.assessment import DependencyEvent, propagate_staleness
from app.legal.open_alvary import OpenAlvaryClient
from app.models.research import (
    ChangeFeedCursor,
    EvidenceSnapshot,
    LegalAssessmentRevision,
    ResearchPlan,
)
from app.research import ledger
from app.research.assessing import load_assessment
from app.services import inquiry_service

_ID_KEYS = ("anchor_id", "source_id", "version_id", "expression_id", "newer_version_id",
            "new_version_id", "previous_version_id")
_WITHDRAWN = ("withdraw", "unavailable", "remov", "takedown", "retract")


def deployment_key(settings: Settings) -> str:
    parts = urlsplit(settings.open_alvary_base_url)
    return f"open_alvary:{parts.hostname}{parts.path.rstrip('/')}"[:128]


@dataclass
class ChangesReport:
    bootstrapped: bool = False
    pages: int = 0
    events: int = 0
    reset: bool = False
    withdrawn: int = 0
    stale: int = 0
    assessments_marked: int = 0
    plan_ids: list[str] = field(default_factory=list)


def classify(event: dict[str, Any]) -> tuple[str, set[str]]:
    """('withdrawn' | 'reset' | 'changed', referenced identifiers)."""
    kind = str(event.get("type") or event.get("kind") or event.get("event_type")
               or event.get("change_type") or "").lower()
    refs: set[str] = set()

    def walk(value: Any, depth: int) -> None:
        if isinstance(value, dict) and depth <= 2:
            for key, item in value.items():
                if key in _ID_KEYS and isinstance(item, str) and item:
                    refs.add(item)
                elif isinstance(item, dict):
                    walk(item, depth + 1)

    walk(event, 0)
    if "reset" in kind:
        return "reset", refs
    if any(token in kind for token in _WITHDRAWN):
        return "withdrawn", refs
    return "changed", refs


async def _snapshots_for(
    session: AsyncSession, refs: set[str],
) -> list[EvidenceSnapshot]:
    if not refs:
        return []
    ids = list(refs)
    rows = (await session.execute(select(EvidenceSnapshot).where(
        EvidenceSnapshot.state.in_(("active", "stale")),
        (EvidenceSnapshot.anchor_id.in_(ids)) | (EvidenceSnapshot.source_id.in_(ids))
        | (EvidenceSnapshot.version_id.in_(ids)) | (EvidenceSnapshot.expression_id.in_(ids)),
    ).with_for_update().execution_options(populate_existing=True))).scalars()
    return list(rows)


async def _propagate(
    session: AsyncSession, affected: dict[str, list[tuple[str, str]]], now: datetime,
    report: ChangesReport,
) -> None:
    """affected: plan_id -> [(event kind, anchor_id)]."""
    if not affected:
        return
    rows = (await session.execute(select(LegalAssessmentRevision).where(
        LegalAssessmentRevision.plan_id.in_(list(affected)),
        LegalAssessmentRevision.state == "current",
    ).with_for_update().execution_options(populate_existing=True))).scalars()
    for row in rows:
        assessment = load_assessment(row.payload)
        events = [DependencyEvent(kind=k, ref_id=a) for k, a in affected[row.plan_id]]  # type: ignore[arg-type]
        staleness = propagate_staleness(assessment, events)
        if not staleness.any_stale:
            continue
        row.state = "stale"
        row.stale_report = {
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
            plan.outcome_reason = "source_changed"
            await inquiry_service.add_turn(
                session, inquiry_id=plan.matter_id, owner_user_id=plan.owner_user_id,
                role="event", kind="assessment_stale", text="",
                data={"plan_id": plan.id, "assessment_id": row.id,
                      "action": staleness.overall_action}, commit=False)
        report.assessments_marked += 1
        if row.plan_id not in report.plan_ids:
            report.plan_ids.append(row.plan_id)


async def consume_changes(
    session: AsyncSession, client: OpenAlvaryClient, *, settings: Settings, now: datetime,
) -> ChangesReport:
    """Read the change feed from the stored cursor. Commits per page."""
    report = ChangesReport()
    key = deployment_key(settings)
    cursor = (await session.execute(select(ChangeFeedCursor).where(
        ChangeFeedCursor.deployment_key == key,
    ).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if cursor is None:
        cursor = ChangeFeedCursor(deployment_key=key)
        session.add(cursor)
        await session.flush()
    if cursor.resume_token is None:
        # First run: start from "now". Units preserved earlier are covered by the
        # currentness recheck that runs before every release.
        first = await client.changes(start="now", limit=1)
        cursor.resume_token = first.resume_token
        cursor.feed_epoch = first.feed_epoch
        cursor.last_polled_at = now
        report.bootstrapped = True
        await session.commit()
        return report
    page_cursor: str | None = None
    for _ in range(settings.research_changes_max_pages):
        page = await client.changes(
            resume_token=cursor.resume_token if page_cursor is None else None,
            cursor=page_cursor, limit=100)
        report.pages += 1
        events = [e.model_dump() for e in page.events or []]
        report.events += len(events)
        epoch_changed = (page.feed_epoch is not None and cursor.feed_epoch is not None
                         and page.feed_epoch != cursor.feed_epoch)
        affected: dict[str, list[tuple[str, str]]] = {}
        reset = epoch_changed
        for event in events:
            kind, refs = classify(event)
            reset = reset or kind == "reset"
            if kind == "reset":
                continue
            for snap in await _snapshots_for(session, refs):
                if kind == "withdrawn":
                    ledger.withdraw(snap, "source_withdrawn")
                    report.withdrawn += 1
                    ev_kind = "source_withdrawn"
                elif snap.state == "active":
                    snap.state = "stale"
                    snap.state_reason = "source_changed"
                    report.stale += 1
                    ev_kind = "newer_version"
                else:
                    continue
                affected.setdefault(snap.plan_id, []).append((ev_kind, snap.anchor_id))
        if reset:
            report.reset = True
            current = (await session.execute(select(EvidenceSnapshot).join(
                LegalAssessmentRevision,
                LegalAssessmentRevision.plan_id == EvidenceSnapshot.plan_id,
            ).where(LegalAssessmentRevision.state == "current",
                    EvidenceSnapshot.state == "active")
                .with_for_update(of=EvidenceSnapshot)
                .execution_options(populate_existing=True))).scalars().unique()
            for snap in current:
                snap.state = "stale"
                snap.state_reason = "feed_reset"
                report.stale += 1
                affected.setdefault(snap.plan_id, []).append(("newer_version", snap.anchor_id))
        await _propagate(session, affected, now, report)
        cursor.resume_token = page.resume_token or cursor.resume_token
        page_cursor = page.next_cursor if page.has_more else None
        cursor.feed_epoch = page.feed_epoch if page.feed_epoch is not None else cursor.feed_epoch
        cursor.events_consumed += len(events)
        cursor.last_polled_at = now
        await session.commit()
        if not page.has_more:
            break
    return report
