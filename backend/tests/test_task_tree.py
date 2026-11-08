"""Task ancestry bounds, atomic message reservations and lifetime stops."""
import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.models.durable import DurableTask, ModelCall, OutboxEvent, ProcessingJob
from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    HumanReview,
    NetworkThread,
)
from app.services import inbox, review_service, task_service
from app.services.durable_step import BudgetExhaustedError, StepRequest, commit_step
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


async def _tree(session, *, max_messages=2):
    personal = await personal_agent(session)
    _, professional, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter, mandate = await grant_test_mandate(
        session, personal_agent=personal, recipients=[professional], max_messages=max_messages)
    mandate.max_hop_depth = 2
    await session.flush()
    root = await task_service.coordination_task(session, mandate)
    child = await task_service.create(
        session, owner_user_id=personal.owner_user_id, agent_id=personal.id, matter_id=matter.id,
        parent_task_id=root.id, goal="Collect options", max_messages=max_messages, max_hop_depth=1,
        recipient_agent_id=professional.id)
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=professional.id,
                           matter_id=matter.id)
    session.add(thread)
    await session.commit()
    return personal, professional, mandate, root, child, thread


def _request(personal, professional, mandate, thread, *, cid, task_id=None):
    return dict(authenticated_agent_id=personal.id, msg=inbox.OutboundMessage(
        thread_id=thread.id, client_message_id=cid, recipient_agent_id=professional.id,
        message_type="service_query", purpose="Collect options", payload=mandate.question,
        mandate_id=mandate.id, task_id=task_id))


async def test_requests_share_ancestor_budget_and_retries_do_not_spend_again(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    kwargs = _request(personal, professional, mandate, thread, cid="one", task_id=child.id)
    first = await inbox.send_message(session, **kwargs)
    replay = await inbox.send_message(session, **kwargs)
    await session.refresh(root)
    await session.refresh(child)
    assert replay.id == first.id and root.messages_used == child.messages_used == 1
    # Omitting task_id still attaches to the same persistent root.
    second_kwargs = _request(personal, professional, mandate, thread, cid="two")
    second = await inbox.send_message(session, **second_kwargs)
    assert second.task_id == root.id
    root_id, child_id, mandate_id = root.id, child.id, mandate.id
    overflow = _request(personal, professional, mandate, thread, cid="three", task_id=child.id)
    with pytest.raises(task_service.TaskLimitError, match="message budget"):
        await inbox.send_message(session, **overflow)
    root = await session.get(DurableTask, root_id)
    child = await session.get(DurableTask, child_id)
    assert root.state == child.state == "expired"
    assert root.messages_used == 2 and child.messages_used == 1
    assert (await session.get(AgentMandate, mandate_id)).messages_used == 2
    assert (await session.execute(select(func.count()).select_from(AgentMessage))).scalar_one() == 2
    assert (await inbox.send_message(session, **kwargs)).id == first.id


async def test_child_limits_and_recipient_cycles_cannot_widen_authority(session):
    personal, professional, _, root, child, _ = await _tree(session)
    base = dict(owner_user_id=personal.owner_user_id, agent_id=personal.id,
                matter_id=root.matter_id, parent_task_id=child.id, goal="Subtask", max_messages=2)
    with pytest.raises(task_service.TaskStateError, match="depth"):
        await task_service.create(session, **base, max_hop_depth=1)
    with pytest.raises(task_service.TaskStateError, match="repeat"):
        await task_service.create(session, **base, recipient_agent_id=professional.id)
    leaf = await task_service.create(session, **base)
    assert leaf.expires_at <= child.expires_at <= root.expires_at
    with pytest.raises(task_service.TaskStateError, match="depth"):
        await task_service.create(session, **{**base, "parent_task_id": leaf.id})
    with pytest.raises(task_service.TaskStateError, match="allowance"):
        await task_service.create(session, **{**base, "max_messages": 3})
    with pytest.raises(task_service.TaskStateError, match="disclosure"):
        await task_service.create(session, **base, recipient_agent_id=personal.id)
    stranger = await personal_agent(session)
    with pytest.raises(task_service.TaskOwnershipError):
        await task_service.create(session, **{**base, "owner_user_id": stranger.owner_user_id})


async def test_parent_controls_preserve_independently_paused_children(session):
    personal, _, _, root, child, _ = await _tree(session)
    sibling = await task_service.create(
        session, owner_user_id=personal.owner_user_id, agent_id=personal.id,
        matter_id=root.matter_id, parent_task_id=root.id, goal="Other branch", max_hop_depth=1,
        max_messages=2)
    await session.commit()
    await task_service.pause(session, task_id=child.id, owner_user_id=personal.owner_user_id)
    await task_service.pause(session, task_id=root.id, owner_user_id=personal.owner_user_id)
    assert root.state == child.state == sibling.state == "paused"
    assert child.paused_by_task_id == child.id and sibling.paused_by_task_id == root.id
    await task_service.resume(session, task_id=root.id, owner_user_id=personal.owner_user_id)
    assert root.state == sibling.state == "queued" and child.state == "paused"
    await task_service.cancel(session, task_id=root.id, owner_user_id=personal.owner_user_id)
    assert root.state == child.state == sibling.state == "cancelled"


async def test_concurrent_sibling_messages_cannot_overspend_the_root(session):
    personal, professional, mandate, root, child, thread = await _tree(session, max_messages=1)
    root_id, mandate_id = root.id, mandate.id
    first = _request(personal, professional, mandate, thread, cid="a", task_id=child.id)
    second = _request(personal, professional, mandate, thread, cid="b")
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def send(kwargs):
        async with maker() as other:
            try:
                return await inbox.send_message(other, **kwargs)
            except task_service.TaskLimitError as exc:
                return exc

    results = await asyncio.wait_for(asyncio.gather(send(first), send(second)), timeout=10)
    assert sum(isinstance(r, AgentMessage) for r in results) == 1
    assert sum(isinstance(r, task_service.TaskLimitError) for r in results) == 1
    await session.refresh(root)
    await session.refresh(mandate)
    assert root.id == root_id and mandate.id == mandate_id
    assert root.messages_used == mandate.messages_used == 1 and root.state == "expired"
    assert (await session.execute(select(func.count()).select_from(AgentMessage))).scalar_one() == 1


async def test_lifetime_sweep_stops_paused_subtrees_without_an_owner_cancel(session):
    personal, _, _, root, child, _ = await _tree(session)
    root_id, child_id = root.id, child.id
    await task_service.pause(session, task_id=root.id, owner_user_id=personal.owner_user_id)
    root.expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    assert await task_service.expire_due_tasks(session) == 1
    await session.refresh(root)
    await session.refresh(child)
    assert root.state == child.state == "expired" and "lifetime" in root.stop_reason
    assert await task_service.expire_due_tasks(session) == 0
    with pytest.raises(LeaseUnavailableError):
        await acquire_lease(session, child_id)
    assert (await session.get(DurableTask, root_id)).state == "expired"


async def test_reply_after_deadline_is_archived_and_stops_pending_jobs(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    msg = await inbox.send_message(session, **_request(
        personal, professional, mandate, thread, cid="one", task_id=child.id))
    job = await processor.enqueue_for_message(session, msg, "j", "p")
    root.expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    reply = await inbox.send_message(session, authenticated_agent_id=professional.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id, client_message_id="late", recipient_agent_id=personal.id,
            message_type="result", purpose="Late", payload='{"text":"Late answer"}',
            in_reply_to=msg.id))
    receipt = (await session.execute(select(AgentInboxReceipt).where(
        AgentInboxReceipt.message_id == reply.id))).scalar_one()
    await session.refresh(job)
    assert root.state == child.state == "expired" and job.state == "cancelled"
    assert receipt.status == "archived_late"


async def test_expiry_during_generation_never_releases_a_reply_or_review(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    msg = await inbox.send_message(session, **_request(
        personal, professional, mandate, thread, cid="one", task_id=child.id))
    job = await processor.enqueue_for_message(session, msg, "j", "p")
    await session.commit()
    root_id, job_id, child_id = root.id, job.id, child.id
    claim = await processor.claim_job(session, job_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "An answer generated after expiry.")

    async def process():
        async with maker() as other:
            return await processor.process(other, WaitingProvider(), claim)

    running = asyncio.create_task(process())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        async with maker() as other:
            current = await other.get(DurableTask, root_id)
            current.expires_at = await task_service.database_time(other) - timedelta(seconds=1)
            await other.commit()
    finally:
        finish.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await asyncio.wait_for(running, timeout=5)
    async with maker() as other:
        assert (await other.get(DurableTask, child_id)).state == "expired"
        assert (await other.get(ProcessingJob, job_id)).state == "cancelled"
        review_count = (await other.execute(
            select(func.count()).select_from(HumanReview))).scalar_one()
        message_count = (await other.execute(
            select(func.count()).select_from(AgentMessage))).scalar_one()
        assert review_count == 0 and message_count == 1


async def test_durable_step_reserves_parent_budget_and_rolls_back_failed_step_writes(session):
    _, _, _, root, child, _ = await _tree(session, max_messages=1)
    child_id, root_id = child.id, root.id
    lease = await acquire_lease(session, child_id)
    await commit_step(session, StepRequest(
        task_id=child_id, step_id="one", fencing_token=lease.fencing_token,
        expected_state_revision=0,
        input_hash="h", next_state="running", message_cost=1))
    await session.refresh(root)
    assert root.messages_used == 1
    # A failed action must not accidentally commit unrelated staged work.
    session.add(OutboxEvent(
        task_id=child_id, type="peer_message", payload="{}", payload_hash="h",
        idempotency_key="must_rollback"))
    await session.flush()
    with pytest.raises(BudgetExhaustedError):
        await commit_step(session, StepRequest(
            task_id=child_id, step_id="two", fencing_token=lease.fencing_token,
            expected_state_revision=1,
            input_hash="h2", next_state="running", message_cost=1))
    root = await session.get(DurableTask, root_id)
    assert root.state == "expired"
    event_count = (await session.execute(select(func.count()).select_from(OutboxEvent).where(
        OutboxEvent.idempotency_key == "must_rollback"))).scalar_one()
    assert event_count == 0


async def test_expired_work_is_stopped_before_calling_the_model(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    msg = await inbox.send_message(session, **_request(
        personal, professional, mandate, thread, cid="one", task_id=child.id))
    job = await processor.enqueue_for_message(session, msg, "j", "p")
    root_id, child_id, job_id = root.id, child.id, job.id
    root.expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    assert await processor.claim_job(session, job_id) is None
    assert (await session.get(DurableTask, root_id)).state == "expired"
    assert (await session.get(DurableTask, child_id)).state == "expired"
    current = await session.get(ProcessingJob, job_id)
    assert current.state == "cancelled" and current.attempts == 0
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 0


async def test_review_cannot_release_after_ancestor_deadline(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    msg = await inbox.send_message(session, **_request(
        personal, professional, mandate, thread, cid="one", task_id=child.id))
    job = await processor.enqueue_for_message(session, msg, "j", "p")
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, MockProvider(), claim)
    review = await session.get(HumanReview, outcome["review_id"])
    review_id = review.id
    root.expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    with pytest.raises(task_service.TaskLimitError) as error:
        await review_service.approve(
            session, review_id=review_id, reviewer_user_id=professional.owner_user_id,
            reply_scope=SCOPE, approved_content=review.draft_content)
    await session.rollback()
    await task_service.stop_for_limit(session, error.value)
    review = await session.get(HumanReview, review_id)
    assert review.state == "invalidated" and review.sent_message_id is None


async def test_unbound_branches_cannot_repeat_recipient_or_expand_granted_hops(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    leaf = await task_service.create(
        session, owner_user_id=personal.owner_user_id, agent_id=personal.id,
        matter_id=root.matter_id, parent_task_id=child.id, goal="Unbound child", max_messages=2)
    await session.commit()
    root_id = root.id
    repeated = _request(personal, professional, mandate, thread, cid="repeat", task_id=leaf.id)
    expanded = _request(personal, professional, mandate, thread, cid="expanded", task_id=root_id)
    with pytest.raises(task_service.TaskStateError, match="repeat"):
        await inbox.send_message(session, **repeated)
    root = await session.get(DurableTask, root_id, populate_existing=True)
    root.max_hop_depth = 3
    await session.commit()
    with pytest.raises(task_service.TaskStateError, match="confirmed permission"):
        await inbox.send_message(session, **expanded)


async def test_parent_resume_expires_an_overdue_branch_without_reviving_it(session):
    personal, _, _, root, child, _ = await _tree(session)
    await task_service.pause(session, task_id=root.id, owner_user_id=personal.owner_user_id)
    child.expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    await task_service.resume(session, task_id=root.id, owner_user_id=personal.owner_user_id)
    assert root.state == "queued" and child.state == "expired"
