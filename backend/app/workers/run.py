"""ONE-SHOT DEVELOPMENT RUNNER — not a deployment path.

`python -m app.workers.run [--max-jobs N]` claims and processes up to N queued
jobs from the database and exits. It is a local convenience for development
without a worker service; it does not loop, poll, sleep or wait for work, and it
refuses to run in production.

The deployed worker is the private Cloud Run Service in app/workers/service.py
(min-instances=0, woken per job by authenticated Cloud Tasks requests, with a
Cloud Scheduler reconcile sweep for missed wakes; decision D35). There is no
always-on polling worker.
"""
from __future__ import annotations

import argparse
import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.llm.factory import get_provider
from app.models.durable import OutboxEvent
from app.services import consultations, held_requests
from app.workers.processor import run_once
from app.workers.service import deliver_held_request_outbox

log = logging.getLogger("recourse.worker")

_LOCAL_OUTBOX_TYPES = (
    consultations.OUTBOX_TYPE_CONSULTATION_DELIVER,
    held_requests.OUTBOX_TYPE_HELD_RELEASE,
)


async def drain_pending_outbox(session: AsyncSession, *, limit: int = 50) -> int:
    """Drain pending consultation delivery and held-request release outbox rows."""
    rows = (
        await session.execute(
            select(OutboxEvent.id, OutboxEvent.type)
            .where(
                OutboxEvent.type.in_(_LOCAL_OUTBOX_TYPES),
                OutboxEvent.status == "pending",
            )
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(limit)
        )
    ).all()
    if not rows:
        return 0
    drained = 0
    for event_id, event_type in rows:
        if event_type == consultations.OUTBOX_TYPE_CONSULTATION_DELIVER:
            res = await consultations.deliver_consultation_via_outbox(
                session, outbox_event_id=event_id
            )
            log.info("drained consultation outbox %s: %s", event_id, res.get("outcome"))
        elif event_type == held_requests.OUTBOX_TYPE_HELD_RELEASE:
            res = await deliver_held_request_outbox(session, event_id=event_id)
            log.info("drained held-release outbox %s: %s", event_id, res.get("outcome"))
        drained += 1
    await session.commit()
    return drained


async def main(max_jobs: int) -> int:
    if get_settings().environment == "production":
        raise SystemExit("the one-shot development runner is refused in production")
    provider = get_provider()
    outbox_limit = max(max_jobs, 1)
    async with SessionLocal() as session:
        drained_before = await drain_pending_outbox(session, limit=outbox_limit)
    processed = 0
    while processed < max_jobs:
        async with SessionLocal() as session:
            outcome = await run_once(session, provider)
        if outcome is None:
            break
        processed += 1
        log.info("processed job: %s", outcome.get("outcome"))
    async with SessionLocal() as session:
        drained_after = await drain_pending_outbox(session, limit=outbox_limit)
    log.info(
        "one-shot runner finished: %d job(s) processed, %d outbox event(s) drained",
        processed,
        drained_before + drained_after,
    )
    return processed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-jobs", type=int, default=10)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main(args.max_jobs))
