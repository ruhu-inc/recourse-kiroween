"""Task controls suppress future work and fence results already in progress."""
import asyncio
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.models.durable import DurableTask, OutboxEvent, ProcessingJob
from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    HumanReview,
    NetworkThread,
)
from app.services import inbox, review_service, task_service
from app.services.durable_step import StaleLeaseError, StepRequest, commit_step
from app.services.lease import LeaseUnavailableError, acquire_lease
from app.workers import processor
from tests.conftest import (
    SCOPE,
    grant_test_mandate,
    personal_agent,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


async def _linked_task(session):
    personal = await personal_agent(session)
    lawyer, professional, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter, mandate = await grant_test_mandate(
        session, personal_agent=personal, recipients=[professional])
    task = DurableTask(owner_user_id=personal.owner_user_id, agent_id=personal.id,
                       matter_id=matter.id, goal="Collect professional options")
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=professional.id,
                           matter_id=matter.id)
    session.add_all([task, thread])
    await session.flush()
    message, _ = await inbox.stage_message(session, authenticated_agent_id=personal.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id, client_message_id="request", recipient_agent_id=professional.id,
            message_type="service_query", purpose="Contact", payload=mandate.question,
            mandate_id=mandate.id, task_id=task.id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    return personal, lawyer, professional, mandate, task, thread, message, job


@pytest.mark.scenario("A12")
async def test_pause_and_resume_preserve_state_and_fence_worker_claims(session):
    personal, _, _, _, task, _, _, job = await _linked_task(session)
    task_id, owner_id = task.id, personal.owner_user_id
    task.state = "waiting_for_agent"
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    await task_service.pause(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    await session.refresh(job)
    assert task.state == "paused" and task.paused_from_state == "waiting_for_agent"
    assert job.state == "paused" and job.lease_token > claim.lease_token
    assert await processor.claim_job(session, job.id) is None
    with pytest.raises(LeaseUnavailableError):
        await acquire_lease(session, task_id)
    await session.refresh(task)
    with pytest.raises(StaleLeaseError):
        await commit_step(session, StepRequest(
            task_id=task.id, step_id="paused", fencing_token=task.lease_fencing_token,
            expected_state_revision=task.state_revision, input_hash="h", next_state="running"))
    await session.refresh(task)
    revision = task.state_revision
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    assert task.state_revision == revision
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    await session.refresh(job)
    assert task.state == "waiting_for_agent" and task.paused_from_state is None
    assert job.state == "queued" and job.dispatch_seq == 1
    assert job.dispatched_at is None


async def test_cancellation_stops_pending_effects_and_preserves_in_flight_status(session):
    personal, _, _, _, task, _, _, job = await _linked_task(session)
    events = [OutboxEvent(task_id=task.id, type="peer_message", payload="{}", payload_hash="h",
                          idempotency_key=f"event_{state}", status=state)
              for state in ("pending", "dispatching", "delivered")]
    session.add_all(events)
    await session.commit()
    await task_service.pause(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    assert [e.status for e in events] == ["paused", "reconciliation_required", "delivered"]
    await task_service.resume(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    assert [e.status for e in events] == ["pending", "reconciliation_required", "delivered"]
    await task_service.cancel(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    await session.refresh(job)
    assert task.state == "cancelled" and task.cancel_requested
    assert job.state == "cancelled" and json.loads(job.outcome)["outcome"] == "cancelled"
    assert [e.status for e in events] == ["cancelled", "reconciliation_required", "delivered"]
    revision = task.state_revision
    await task_service.cancel(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    assert task.state_revision == revision
    with pytest.raises(task_service.TaskStateError):
        await task_service.resume(session, task_id=task.id, owner_user_id=personal.owner_user_id)


async def test_resume_rechecks_revoked_disclosure_permission(session):
    personal, _, _, mandate, task, _, _, _ = await _linked_task(session)
    await task_service.pause(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        changed = await other.get(AgentMandate, mandate.id)
        changed.state = "revoked"
        await other.commit()
    assert mandate.state == "active"  # the owner's session still has its old snapshot
    with pytest.raises(task_service.TaskStateError, match="renewed disclosure"):
        await task_service.resume(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    await session.refresh(task)
    assert task.state == "paused"


@pytest.mark.scenario("A15")
async def test_control_cancel_works_after_mandate_revocation_without_new_processing(session):
    personal, _, professional, mandate, task, thread, _, job = await _linked_task(session)
    mandate.state = "revoked"
    await session.commit()
    message, _ = await inbox.stage_message(session, authenticated_agent_id=personal.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id, client_message_id="cancel", recipient_agent_id=professional.id,
            message_type="cancel", purpose="Stop", task_id=task.id))
    assert await processor.enqueue_for_message(session, message, "j") is None
    await session.commit()
    await session.refresh(job)
    assert task.state == "cancelled" and job.state == "cancelled"
    assert message.mandate_id is None


async def test_late_peer_reply_is_archived_and_cannot_restart_cancelled_work(session):
    personal, _, professional, _, task, thread, origin, _ = await _linked_task(session)
    await task_service.cancel(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    revision = task.state_revision
    reply = await inbox.send_message(session, authenticated_agent_id=professional.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id, client_message_id="late", recipient_agent_id=personal.id,
            message_type="result", purpose="Late answer", payload='{"text":"A late reply"}',
            in_reply_to=origin.id))
    receipt = (await session.execute(select(AgentInboxReceipt).where(
        AgentInboxReceipt.message_id == reply.id))).scalar_one()
    assert reply.task_id == task.id and receipt.status == "archived_late"
    assert await processor.enqueue_for_message(session, reply, "j") is None
    assert task.state == "cancelled" and task.state_revision == revision


async def test_paused_reply_is_held_for_resume_not_discarded(session):
    personal, _, professional, _, task, thread, origin, _ = await _linked_task(session)
    await task_service.pause(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    reply = await inbox.send_message(session, authenticated_agent_id=professional.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id, client_message_id="held", recipient_agent_id=personal.id,
            message_type="result", purpose="Reply while paused", payload='{"text":"An answer"}',
            in_reply_to=origin.id))
    receipt = (await session.execute(select(AgentInboxReceipt).where(
        AgentInboxReceipt.message_id == reply.id))).scalar_one()
    assert receipt.status == "held_for_resume"
    await task_service.resume(session, task_id=task.id, owner_user_id=personal.owner_user_id)
    await session.refresh(receipt)
    assert receipt.status == "received"
    assert json.loads(reply.payload)["text"] == "An answer"


async def test_paused_review_cannot_release_until_owner_resumes(session):
    personal, lawyer, _, _, task, _, _, job = await _linked_task(session)
    lawyer_id = lawyer.id
    task_id, owner_id = task.id, personal.owner_user_id
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, MockProvider(), claim)
    review = await session.get(HumanReview, outcome["review_id"])
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    with pytest.raises(task_service.TaskStateError, match="Paused"):
        await review_service.approve(session, review_id=review.id, reviewer_user_id=lawyer_id,
                                     reply_scope=SCOPE, approved_content=review.draft_content)
    await session.refresh(review)
    assert review.state == "pending"
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    approved = await review_service.approve(
        session, review_id=review.id, reviewer_user_id=lawyer_id,
        reply_scope=SCOPE, approved_content=review.draft_content)
    assert approved.state == "approved"


async def test_cancellation_during_model_call_rolls_back_late_review_and_timeline(session):
    personal, _, _, _, task, _, _, job = await _linked_task(session)
    task_id, job_id, owner_id = task.id, job.id, personal.owner_user_id
    claim = await processor.claim_job(session, job_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "A generated answer after cancellation.")

    async def process():
        async with maker() as other:
            return await processor.process(other, WaitingProvider(), claim)

    running = asyncio.create_task(process())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        async with maker() as other:
            await task_service.cancel(other, task_id=task_id, owner_user_id=owner_id)
    finally:
        finish.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await asyncio.wait_for(running, timeout=5)
    async with maker() as other:
        assert (await other.get(ProcessingJob, job_id)).state == "cancelled"
        assert (await other.execute(select(func.count()).select_from(HumanReview).where(
            HumanReview.task_id == task_id))).scalar_one() == 0
        assert (await other.execute(select(func.count()).select_from(AgentMessage).where(
            AgentMessage.task_id == task_id, AgentMessage.message_type == "result",
        ))).scalar_one() == 0


async def test_a_job_paused_on_its_last_attempt_can_still_run_after_resume(session):
    """A pause ends an attempt that did nothing wrong. Counting it left a job
    paused on its final attempt unclaimable, to be failed by the next sweep."""
    from sqlalchemy import text

    personal, _, _, _, task, _, _, job = await _linked_task(session)
    task_id, owner_id, job_id = task.id, personal.owner_user_id, job.id
    task.state = "waiting_for_agent"
    await session.commit()
    # Two earlier attempts failed; the third and last is running.
    await session.execute(text("UPDATE processing_jobs SET attempts = :n WHERE id = :id"),
                          {"n": processor.MAX_ATTEMPTS - 1, "id": job_id})
    await session.commit()
    claim = await processor.claim_job(session, job_id)
    await session.refresh(job)
    assert claim is not None and job.attempts == processor.MAX_ATTEMPTS
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    await session.refresh(job)
    assert job.state == "paused" and job.attempts == processor.MAX_ATTEMPTS - 1
    # A job paused while only queued had no attempt in flight to give back.
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    await session.refresh(job)
    assert job.attempts == processor.MAX_ATTEMPTS - 1
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    resumed = await processor.claim_job(session, job_id)
    assert resumed is not None and resumed.lease_token > claim.lease_token
    outcome = await processor.process(session, MockProvider(), resumed)
    assert outcome["outcome"] == "review_opened"
