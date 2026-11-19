"""Durable request processing (R12/R22) on the real request path.

Reproduces the review's defects and confirms they are closed:
- sending the same review request twice created two pending reviews;
- peer delivery ran the model inside the HTTP request with no durable job.
Also covers worker crash/takeover with fenced completion.
"""
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.llm.mock_provider import MockProvider
from app.models.durable import DurableTask, ProcessingJob
from app.models.network import AgentMessage, HumanReview
from app.services.inbox import OutboundMessage
from app.services.task_service import database_time
from app.workers import processor
from tests.conftest import (
    grant_test_mandate,
    personal_agent,
    published_professional,
    requires_pg,
    stage_approved_request,
)

pytestmark = requires_pg


async def _send(session, me, firm, thread, mandate, cid="q1"):
    import json as _json
    payload = _json.dumps({"question": "Strategy?", "category": "p"})
    msg, created = await stage_approved_request(
        session,
        authenticated_agent_id=me.id,
        msg=OutboundMessage(
            thread_id=thread.id,
            client_message_id=cid,
            recipient_agent_id=firm.id,
            message_type="review_request",
            purpose="review request",
            payload=payload,
            mandate_id=mandate.id,
        ),
    )
    job = await processor.enqueue_for_message(session, msg, "j", "p")
    await session.commit()
    return msg, job, created


async def _setup(session, modes=None):
    from app.models.network import NetworkThread
    _, firm, _, _ = await published_professional(
        session, action_modes=modes or {"review_request": "human_required"})
    me = await personal_agent(session)
    _, mandate = await grant_test_mandate(session, personal_agent=me, recipients=[firm],
                                          message_types=("review_request",),
                                          question=json.dumps(
                                              {"question": "Strategy?", "category": "p"}))
    thread = NetworkThread(initiator_agent_id=me.id, recipient_agent_id=firm.id,
                           matter_id=mandate.matter_id)
    session.add(thread)
    await session.commit()
    return me, firm, thread, mandate


async def _count(session, model, *where):
    return (await session.execute(select(func.count()).select_from(model).where(*where))).scalar()


async def test_message_and_job_commit_together(session):
    me, firm, thread, mandate = await _setup(session)
    msg, job, _ = await _send(session, me, firm, thread, mandate)
    assert job.state == "queued"
    assert job.message_id == msg.id
    # Nothing processed yet: the HTTP path no longer runs the model inline.
    assert await _count(session, HumanReview) == 0


async def test_duplicate_send_processes_once(session):
    """Reproduced defect: the same review request sent twice created two reviews."""
    me, firm, thread, mandate = await _setup(session)
    _, job1, created1 = await _send(session, me, firm, thread, mandate)
    _, job2, created2 = await _send(session, me, firm, thread, mandate)
    assert created1 and not created2
    assert job1.id == job2.id
    await processor.run_once(session, MockProvider())
    assert await processor.run_once(session, MockProvider()) is None  # nothing left
    assert await _count(session, HumanReview) == 1


async def test_worker_crash_then_takeover_without_duplicate(session, enable_autonomous_release):
    from app.models.network import NetworkThread

    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"},
    )
    me = await personal_agent(session)
    payload = json.dumps({"question": "Do you handle this?", "category": "p"})
    matter, mandate = await grant_test_mandate(
        session, personal_agent=me, recipients=[firm],
        message_types=("service_query",), question=payload,
    )
    thread = NetworkThread(
        initiator_agent_id=me.id, recipient_agent_id=firm.id, matter_id=matter.id,
    )
    session.add(thread)
    await session.commit()
    origin, _ = await stage_approved_request(
        session,
        authenticated_agent_id=me.id,
        msg=OutboundMessage(
            thread_id=thread.id,
            client_message_id="q1",
            recipient_agent_id=firm.id,
            message_type="service_query",
            purpose="service_query",
            payload=payload,
            mandate_id=mandate.id,
        ),
    )
    job = await processor.enqueue_for_message(session, origin, "j", "p")
    await session.commit()
    crashed = await processor.claim_job(session, job.id)  # worker A claims, then dies
    assert crashed is not None
    expired = await database_time(session) - timedelta(seconds=1)
    task = await session.get(DurableTask, origin.task_id)
    task.lease_expires_at = job.lease_expires_at = expired
    await session.commit()
    takeover = await processor.claim_job(session, job.id)
    assert takeover.lease_token > crashed.lease_token
    out = await processor.process(session, MockProvider(), takeover)
    assert out["outcome"] == "answered"
    # Worker A wakes up and tries to finish: fenced out, nothing committed.
    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, MockProvider(), crashed)
    replies = await _count(session, AgentMessage, AgentMessage.message_type == "result")
    assert replies == 1


async def test_live_lease_cannot_be_stolen(session):
    me, firm, thread, mandate = await _setup(session)
    _, job, _ = await _send(session, me, firm, thread, mandate)
    assert await processor.claim_job(session, job.id) is not None
    assert await processor.claim_job(session, job.id) is None  # lease still live


async def test_unpublished_recipient_fails_job_cleanly(session):
    from app.models.professional import AgentConfiguration
    me, firm, thread, mandate = await _setup(session)
    _, job, _ = await _send(session, me, firm, thread, mandate)
    cfg = (await session.execute(select(AgentConfiguration)
                                 .where(AgentConfiguration.agent_id == firm.id))).scalar_one()
    cfg.status = "suspended"
    await session.commit()
    out = await processor.run_once(session, MockProvider())
    assert out["outcome"] == "failed"
    await session.refresh(job)
    assert job.state == "failed"
    assert await _count(session, HumanReview) == 0
    _ = ProcessingJob
