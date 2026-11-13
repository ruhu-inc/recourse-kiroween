"""Failure timeline event (consent 24.6), no-deadline task closure (durable 17.4)
and isolated reconcile passes (durable task 1.1)."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from app.models.conversation import ConversationTurn
from app.models.durable import DurableTask, ProcessingJob
from app.services import worker_failure
from app.services.task_service import database_time
from app.workers import processor
from tests.conftest import requires_pg
from tests.test_processor import _send, _setup

pytestmark = requires_pg

LEAKY = "SECRET-FACT-VALUE draft text"


async def _failed_turns(session, matter_id):
    return (await session.execute(select(ConversationTurn).where(
        ConversationTurn.inquiry_id == matter_id, ConversationTurn.kind == "failed",
    ))).scalars().all()


async def test_failed_job_writes_exactly_one_plain_event(session):
    me, firm, thread, mandate = await _setup(session)
    _, job, _ = await _send(session, me, firm, thread, mandate)
    matter_id, firm_id, job_id = mandate.matter_id, firm.id, job.id
    claim = await processor.claim_job(session, job_id)
    await worker_failure.record(session, claim, reason=f"boom: {LEAKY}")
    turns = await _failed_turns(session, matter_id)
    assert len(turns) == 1 and turns[0].role == "event"
    data = json.loads(turns[0].data)
    assert data["recipient_agent_id"] == firm_id
    assert data["reason_code"] == "processing_failed"
    assert "SECRET" not in turns[0].data and "SECRET" not in turns[0].text
    # Replaying the committed failure writes no second event.
    await worker_failure.record(session, claim, reason=f"boom: {LEAKY}")
    assert len(await _failed_turns(session, matter_id)) == 1


async def test_fenced_out_worker_writes_no_event(session):
    me, firm, thread, mandate = await _setup(session)
    _, job, _ = await _send(session, me, firm, thread, mandate)
    matter_id, job_id = mandate.matter_id, job.id
    old = await processor.claim_job(session, job_id)
    expired = await database_time(session) - timedelta(seconds=1)
    task = (await session.execute(select(DurableTask))).scalars().one()
    task.lease_expires_at = expired
    (await session.get(ProcessingJob, job_id, populate_existing=True)).lease_expires_at = expired
    await session.commit()
    assert await processor.claim_job(session, job_id) is not None
    with pytest.raises(processor.StaleJobLeaseError):
        await worker_failure.record(session, old, reason="stale")
    assert await _failed_turns(session, matter_id) == []


async def test_task_without_deadline_fails_once_and_is_not_woken_again(session):
    me, firm, thread, mandate = await _setup(session)
    _, job, _ = await _send(session, me, firm, thread, mandate)
    matter_id, job_id = mandate.matter_id, job.id
    await session.execute(text("UPDATE durable_tasks SET expires_at = NULL"))
    await session.commit()
    assert await processor.claim_job(session, job_id) is None
    row = await session.get(ProcessingJob, job_id, populate_existing=True)
    assert row.state == "failed" and row.attempts == 1
    assert "no deadline" in (row.error or "")
    turns = await _failed_turns(session, matter_id)
    assert len(turns) == 1 and json.loads(turns[0].data)["reason_code"] == "no_deadline"
    assert await processor.claim_job(session, job_id) is None
    assert await processor.claim_next(session) is None
    row = await session.get(ProcessingJob, job_id, populate_existing=True)
    assert row.attempts == 1
    assert await session.scalar(select(func.count()).select_from(ConversationTurn).where(
        ConversationTurn.kind == "failed")) == 1
