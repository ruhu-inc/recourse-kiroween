"""Timed task/job leases and exact replay identity under concurrent work."""
import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.llm.task_provider import TaskModelProvider
from app.models.durable import (
    ApplicationStepCommit,
    DurableTask,
    ModelCall,
    OutboxEvent,
    ProcessingJob,
)
from app.models.identity import AgentIdentity
from app.models.network import AgentMandate, AgentMessage, HumanReview
from app.services import model_allowance, model_budget, task_service
from app.services.durable_step import StaleLeaseError, StepConflictError, StepRequest, commit_step
from app.services.lease import Lease, LeaseUnavailableError, acquire_lease
from app.workers import processor
from tests.conftest import requires_pg
from tests.test_durable_step import _seed_task
from tests.test_model_budget import MESSAGES, _plan, _work
from tests.test_restart_recovery import _seed

pytestmark = requires_pg


def _step(task_id, token=1, **kwargs):
    data = dict(task_id=task_id, step_id="first", fencing_token=token,
                expected_state_revision=0, input_hash="fixture_input", next_state="running",
                outbox_type="peer_message", outbox_payload={"to": "fixture_recipient"},
                outbox_idempotency_key=f"action_{task_id}", message_cost=1)
    return StepRequest(**{**data, **kwargs})


async def _count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def test_live_task_lease_cannot_be_stolen_and_expired_token_cannot_commit(session):
    task = await _seed(session)
    task_id = task.id
    original = await acquire_lease(session, task_id)
    with pytest.raises(LeaseUnavailableError):
        await acquire_lease(session, task_id)
    current = await session.get(DurableTask, task_id)
    assert current.lease_fencing_token == original.fencing_token
    current.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    with pytest.raises(StaleLeaseError):
        await commit_step(session, _step(task_id, original.fencing_token))
    assert await _count(session, ApplicationStepCommit) == await _count(session, OutboxEvent) == 0
    replacement = await acquire_lease(session, task_id)
    assert replacement.fencing_token == original.fencing_token + 1
    await commit_step(session, _step(task_id, replacement.fencing_token))


async def test_concurrent_task_lease_claims_have_one_winner(session):
    task_id = (await _seed(session)).id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def claim():
        async with maker() as other:
            try:
                return await acquire_lease(other, task_id)
            except LeaseUnavailableError as exc:
                return exc

    claims = await asyncio.wait_for(asyncio.gather(claim(), claim()), timeout=10)
    assert sum(isinstance(item, Lease) for item in claims) == 1
    assert sum(isinstance(item, LeaseUnavailableError) for item in claims) == 1


async def test_wait_releases_lease_and_replay_does_not_reopen_waiting_work(session):
    task_id = (await _seed(session)).id
    lease = await acquire_lease(session, task_id)
    request = _step(task_id, lease.fencing_token, next_state="waiting_for_agent")
    await commit_step(session, request)
    assert (await session.get(DurableTask, task_id)).lease_expires_at is None
    with pytest.raises(StaleLeaseError):
        await commit_step(session, replace(request, step_id="unauthorised_continuation"))
    second = await acquire_lease(session, task_id)
    await commit_step(session, replace(request, fencing_token=second.fencing_token,
                                      expected_state_revision=second.state_revision))
    row = await session.get(DurableTask, task_id)
    assert row.state == "waiting_for_agent" and row.state_revision == 1
    assert row.messages_used == 1 and await _count(session, OutboxEvent) == 1


async def test_legacy_token_without_a_timed_lease_is_not_an_execution_grant(session):
    task_id = (await _seed(session)).id
    with pytest.raises(StaleLeaseError):
        await commit_step(session, _step(task_id, token=1))
    assert await _count(session, ApplicationStepCommit) == 0
    lease = await acquire_lease(session, task_id)
    await commit_step(session, _step(task_id, lease.fencing_token))


async def test_local_step_id_can_be_used_by_different_tasks(session):
    first = (await _seed_task(session)).id
    second = (await _seed_task(session)).id
    await commit_step(session, _step(first))
    await commit_step(session, _step(second))
    assert await _count(session, ApplicationStepCommit) == 2
    assert await _count(session, OutboxEvent) == 2


@pytest.mark.parametrize("change", [
    {"outbox_payload": {"to": "different_recipient"}}, {"outbox_type": "another_effect"},
    {"message_cost": 2}, {"next_state": "waiting_for_lawyer"},
])
async def test_same_input_hash_cannot_mask_changed_step_or_action_intent(session, change):
    task_id = (await _seed_task(session)).id
    original = _step(task_id)
    await commit_step(session, original)
    with pytest.raises(StepConflictError):
        await commit_step(session, replace(original, **change))
    row = await session.get(DurableTask, task_id)
    assert row.state_revision == 1 and row.messages_used == 1
    assert await _count(session, OutboxEvent) == 1


async def test_action_key_cannot_be_taken_by_a_different_task(session):
    first = (await _seed_task(session)).id
    second = (await _seed_task(session)).id
    await commit_step(session, _step(first))
    with pytest.raises(StepConflictError):
        await commit_step(session, _step(second, outbox_idempotency_key=f"action_{first}"))
    row = await session.get(DurableTask, second)
    assert row.state_revision == row.messages_used == 0
    assert await _count(session, ApplicationStepCommit) == 1


@pytest.mark.parametrize("flush", [False, True])
async def test_stale_guard_discards_staged_application_writes(session, flush):
    task_id = (await _seed_task(session)).id
    session.add(OutboxEvent(task_id=task_id, type="staged", payload="{}", payload_hash="h",
                           idempotency_key="must_not_commit"))
    if flush:
        await session.flush()
    with pytest.raises(StaleLeaseError):
        await commit_step(session, _step(task_id, token=9))
    await session.commit()  # A caller cannot accidentally commit the rejected output later.
    assert await _count(session, OutboxEvent) == 0


async def test_exact_replay_discards_new_staged_output_and_preserves_cancellation(session):
    task = await _seed_task(session)
    task_id, owner_id = task.id, task.owner_user_id
    request = _step(task_id)
    await commit_step(session, request)
    await task_service.cancel(session, task_id=task_id, owner_user_id=owner_id)
    session.add(OutboxEvent(task_id=task_id, type="staged", payload="{}", payload_hash="h",
                           idempotency_key="replay_must_not_commit"))
    await commit_step(session, request)
    assert (await session.get(DurableTask, task_id)).state == "cancelled"
    assert await _count(session, OutboxEvent) == 1


async def test_lease_acquisition_does_not_commit_pending_application_output(session):
    task_id = (await _seed(session)).id
    session.add(OutboxEvent(task_id=task_id, type="staged", payload="{}", payload_hash="h",
                           idempotency_key="lease_must_not_commit"))
    with pytest.raises(LeaseUnavailableError, match="clean transaction"):
        await acquire_lease(session, task_id)
    await session.commit()
    assert await _count(session, OutboxEvent) == 0


async def test_legacy_step_without_a_full_intent_hash_cannot_be_blindly_replayed(session):
    task_id = (await _seed_task(session)).id
    session.add(ApplicationStepCommit(task_id=task_id, step_id="first", fencing_token=1,
        input_hash="fixture_input", request_hash=None, state_after="running"))
    await session.commit()
    with pytest.raises(StepConflictError, match="complete intent"):
        await commit_step(session, _step(task_id))
    assert await _count(session, OutboxEvent) == 0


async def test_corrupted_recorded_action_cannot_be_recreated_on_replay(session):
    task_id = (await _seed_task(session)).id
    request = _step(task_id)
    await commit_step(session, request)
    action = (await session.execute(select(OutboxEvent))).scalar_one()
    action.payload = '{"to":"unapproved_recipient"}'
    await session.commit()
    with pytest.raises(StepConflictError, match="reconciliation"):
        await commit_step(session, request)
    assert await _count(session, OutboxEvent) == 1


async def test_expiry_during_token_counting_prevents_a_new_paid_reservation(session):
    _root, child, claim = await _work(session)
    child_id, job_id = child.id, claim.job_id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingCounter(MockProvider):
        async def plan_completion(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return await super().plan_completion(messages, **kwargs)

        async def complete(self, messages, **kwargs):
            pytest.fail("expired lease must not start inference")

    wrapped = TaskModelProvider(WaitingCounter(), sessions=maker, task_id=child_id,
                               job_id=job_id, lease_token=claim.lease_token)
    running = asyncio.create_task(wrapped.complete(MESSAGES))
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        job = await session.get(ProcessingJob, job_id)
        job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
        await session.commit()
    finally:
        finish.set()
    with pytest.raises(model_budget.ModelLeaseError):
        await asyncio.wait_for(running, timeout=5)
    assert await _count(session, ModelCall) == 0


async def test_expiry_during_generation_preserves_usage_but_rolls_back_the_review(session):
    _root, _child, claim = await _work(session)
    job_id = claim.job_id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "A completed scoped service response.")

    async def process():
        async with maker() as other:
            return await processor.process(other, WaitingProvider(), claim)

    running = asyncio.create_task(process())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        job = await session.get(ProcessingJob, job_id)
        job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
        await session.commit()
    finally:
        finish.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await asyncio.wait_for(running, timeout=5)
    receipt = (await session.execute(select(ModelCall))).scalar_one()
    assert receipt.state == "settled" and receipt.accounted_tokens > 0
    assert await _count(session, HumanReview) == 0 and await _count(session, AgentMessage) == 1


async def test_lease_is_rechecked_after_waiting_for_shared_quota_locks(session, monkeypatch):
    _root, child, claim = await _work(session)
    child_id = child.id
    current = await task_service.database_time(session)
    original = model_allowance.lock_current
    after_wait = False

    async def clock(_session):
        return current + timedelta(seconds=360) if after_wait else current

    async def lock_current(*args, **kwargs):
        nonlocal after_wait
        result = await original(*args, **kwargs)
        after_wait = True
        return result

    monkeypatch.setattr(task_service, "database_time", clock)
    monkeypatch.setattr(model_allowance, "lock_current", lock_current)
    with pytest.raises(model_budget.ModelLeaseError):
        await model_budget.reserve(session, task_id=child_id, job_id=claim.job_id,
            lease_token=claim.lease_token, call_key="one", input_hash="h", plan=await _plan())
    await session.rollback()
    assert await _count(session, ModelCall) == 0


async def test_current_owner_and_mandate_limits_are_rechecked_for_bound_work(session):
    root, child, claim = await _work(session)
    child_id, root_id, job_id, mandate_id = child.id, root.id, claim.job_id, root.mandate_id
    mandate = await session.get(AgentMandate, mandate_id)
    mandate.max_hop_depth = 0
    await session.commit()
    with pytest.raises(LeaseUnavailableError):
        await acquire_lease(session, child_id)
    root = await session.get(DurableTask, root_id)
    agent = await session.get(AgentIdentity, root.agent_id)
    agent.status = "suspended"
    mandate = await session.get(AgentMandate, mandate_id)
    mandate.max_hop_depth = 2
    await session.commit()
    with pytest.raises(task_service.TaskPermissionError):
        await model_budget.cached_result(session, task_id=child_id, job_id=job_id,
            lease_token=claim.lease_token, call_key="one", input_hash="h")
    await session.rollback()
    assert await _count(session, ModelCall) == 0
