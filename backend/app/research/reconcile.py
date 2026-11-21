"""Research reconciliation sweep: due waits, gradual-publication gap rechecks,
Open Alvary change-feed consumption, and pending held-assessment review rechecks.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.research import adapter, changes, held_review
from app.research import service as research_service
from app.services import task_service


async def reconcile_held_reviews(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> dict[str, int]:
    """Run a bounded recheck sweep over pending held assessment reviews.

    Automatically invalidates reviews whose cited snapshots changed/withdrew,
    whose assessment was superseded/marked stale, or whose reading changed,
    and expires reviews whose deadline has passed.
    """
    ts = now or await task_service.database_time(session)
    sweep = await held_review.recheck_pending_held_reviews(
        session, now=ts, limit=limit,
    )
    return {
        "examined": sweep.examined,
        "valid": sweep.valid,
        "invalidated": sweep.invalidated,
        "expired": sweep.expired,
    }


async def reconcile_research(
    session: AsyncSession,
    settings: Settings,
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Run one bounded research reconciliation pass including held-review rechecks."""
    ts = now or await task_service.database_time(session)
    report: dict[str, Any] = {
        "resumed": 0,
        "rechecked": 0,
        "changes": None,
        "held_reviews": {"examined": 0, "valid": 0, "invalidated": 0, "expired": 0},
    }
    report["resumed"] = len(await research_service.resume_due(session, now=ts, limit=limit))
    handle = adapter.get_handle()
    if handle.client is not None:
        async with handle.client as client:
            report["rechecked"] = len(
                await research_service.recheck_gap_plans(session, client, limit=limit)
            )
            feed = await changes.consume_changes(
                session,
                client,
                settings=settings,
                now=now or await task_service.database_time(session),
            )
            report["changes"] = {
                "events": feed.events,
                "stale": feed.stale,
                "withdrawn": feed.withdrawn,
                "assessments_marked": feed.assessments_marked,
                "bootstrapped": feed.bootstrapped,
            }
    # Run AFTER change-feed consumption so newly stale/withdrawn snapshots
    # immediately invalidate affected pending held assessment reviews.
    report["held_reviews"] = await reconcile_held_reviews(
        session,
        now=now or await task_service.database_time(session),
        limit=limit,
    )
    return report
