"""Model budgets survive output rollback, concurrent work and worker replacement."""
import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.base import ChatMessage, ModelBudgetUnavailable, ModelResult, ModelRole
from app.llm.mock_provider import MockProvider
from app.llm.task_provider import TaskModelProvider
from app.models.durable import DurableTask, ModelCall, ProcessingJob
from app.models.identity import AgentIdentity
from app.models.network import AgentMandate, AgentMessage, HumanReview
from app.services import inbox, model_budget, review_service, task_service
from app.workers import processor
from tests.conftest import SCOPE, requires_pg
from tests.test_task_tree import _request, _tree

pytestmark = requires_pg
MESSAGES = [ChatMessage(role="user", content="Tell me about your services")]


async def _work(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    message = await inbox.send_message(session, **_request(
        personal, professional, mandate, thread, cid="budgeted", task_id=child.id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    return root, child, claim


async def _plan(*, input_tokens=10, output_tokens=20):
    plan = await MockProvider().plan_completion(
        MESSAGES, role=ModelRole.PRIMARY, max_tokens=output_tokens)
    return replace(plan, input_tokens=input_tokens, input_rate_usd_nanos=100,
                   output_rate_usd_nanos=200)


@pytest.mark.parametrize("change", ["recipient", "message_type"])
async def test_narrowed_peer_permission_prevents_fresh_model_work(session, change):
    root, _, claim = await _work(session)
    mandate = await session.get(AgentMandate, root.mandate_id)
    if change == "recipient":
        mandate.allowed_recipient_agent_ids = ""
    else:
        mandate.allowed_message_types = "review_request"
    await session.commit()

    class MustNotGenerate(MockProvider):
        async def complete(self, *args, **kwargs):
            raise AssertionError("narrowed peer permission must block generation")

    outcome = await processor.process(session, MustNotGenerate(), claim)
    assert outcome["outcome"] == "failed"
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 0
    assert await session.scalar(select(func.count()).select_from(HumanReview)) == 0


def _result(*, input_tokens=10, output_tokens=3):
    return ModelResult(text="A scoped answer.", model="mock/primary", input_tokens=input_tokens,
                       output_tokens=output_tokens, usage_source="test_fixture",
                       finish_reason="stop")


async def test_reservation_and_usage_survive_the_application_transactions_rollback(session):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        receipt = await model_budget.reserve(
            other, task_id=child_id, job_id=claim.job_id, lease_token=claim.lease_token,
            call_key="one", input_hash="h", plan=await _plan())
    child.goal = "An application output that must roll back"
    await session.flush()
    await session.rollback()
    async with maker() as other:
        assert (await other.get(DurableTask, root_id)).tokens_reserved == 30
        await model_budget.settle(other, receipt.id, _result())
    await session.rollback()
    root = await session.get(DurableTask, root_id, populate_existing=True)
    child = await session.get(DurableTask, child_id, populate_existing=True)
    assert child.goal != "An application output that must roll back"
    assert root.tokens_used == child.tokens_used == 13
    assert root.tokens_reserved == child.tokens_reserved == 0
    assert root.cost_accounted_usd_nanos == child.cost_accounted_usd_nanos == 1600
    assert root.cost_reserved_usd_nanos == child.cost_reserved_usd_nanos == 0
    receipt_row = await session.get(ModelCall, receipt.id)
    assert receipt_row.state == "settled" and receipt_row.usage_source == "test_fixture"
    async with maker() as other:
        await model_budget.settle(other, receipt.id, _result())  # duplicate receipt is a no-op
    await session.refresh(root)
    assert root.tokens_used == 13


async def test_concurrent_work_shares_parent_reservations_without_expiring_live_calls(session):
    root, child, claim = await _work(session)
    root.max_tokens = 32
    child.max_tokens = 32
    sibling = await task_service.create(
        session, owner_user_id=child.owner_user_id, agent_id=child.agent_id,
        matter_id=child.matter_id, parent_task_id=root.id, goal="Concurrent branch",
        max_messages=2, max_hop_depth=1, max_tokens=32,
        recipient_agent_id=child.recipient_agent_id,
    )
    job = await session.get(ProcessingJob, claim.job_id)
    origin = await session.get(AgentMessage, job.message_id)
    second_message = AgentMessage(
        thread_id=origin.thread_id, client_message_id="second_work",
        sender_agent_id=origin.sender_agent_id,
        recipient_agent_id=origin.recipient_agent_id, task_id=sibling.id,
        message_type="service_query", purpose=origin.purpose, payload=origin.payload,
        payload_hash=origin.payload_hash, mandate_id=origin.mandate_id)
    session.add(second_message)
    await session.flush()
    second_job = await processor.enqueue_for_message(session, second_message, "j", "p")
    await session.commit()
    second_claim = await processor.claim_job(session, second_job.id)
    root_id, child_id, sibling_id = root.id, child.id, sibling.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    plan = await _plan()

    async def reserve(current):
        async with maker() as other:
            try:
                return await model_budget.reserve(
                    other, task_id=(child_id if current == claim else sibling_id),
                    job_id=current.job_id, lease_token=current.lease_token,
                    call_key="one", input_hash="h", plan=plan)
            except model_budget.ModelBudgetBusy as exc:
                return exc

    results = await asyncio.wait_for(
        asyncio.gather(reserve(claim), reserve(second_claim)), timeout=10)
    reservations = [r for r in results if isinstance(r, model_budget.Reservation)]
    assert len(reservations) == 1
    assert sum(isinstance(r, model_budget.ModelBudgetBusy) for r in results) == 1
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.tokens_reserved == 30 and root.tokens_used == 0 and root.state == "queued"


async def test_settled_result_is_reused_after_worker_lease_replacement(session):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class CountingProvider(MockProvider):
        def __init__(self):
            super().__init__()
            self.calls = 0

        async def complete(self, messages, **kwargs):
            self.calls += 1
            return await super().complete(messages, **kwargs)

    provider = CountingProvider()
    wrapped = TaskModelProvider(provider, sessions=maker, task_id=child_id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    first = await wrapped.complete(MESSAGES)
    job = await session.get(ProcessingJob, claim.job_id)
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    child.lease_expires_at = job.lease_expires_at
    await session.commit()
    replacement = await processor.claim_job(session, claim.job_id)
    assert replacement.lease_token > claim.lease_token
    wrapped = TaskModelProvider(provider, sessions=maker, task_id=child_id,
                                job_id=claim.job_id, lease_token=replacement.lease_token)
    replay = await wrapped.complete(MESSAGES)
    assert replay.text == first.text and provider.calls == 1
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.tokens_used == first.input_tokens + first.output_tokens
    assert (await session.execute(select(func.count()).select_from(ModelCall))).scalar_one() == 1


async def test_task_token_exhaustion_prevents_inference_and_persists_the_stop(session):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    root.max_tokens = 0
    child.max_tokens = 0
    await session.commit()

    class NeverCall(MockProvider):
        async def complete(self, messages, **kwargs):
            pytest.fail("exhausted tasks must not invoke inference")

    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, NeverCall(), claim)
    root = await session.get(DurableTask, root_id)
    child = await session.get(DurableTask, child_id)
    assert root.state == child.state == "expired" and "token budget" in root.stop_reason
    assert (await session.get(ProcessingJob, claim.job_id)).state == "cancelled"
    assert (await session.execute(select(func.count()).select_from(ModelCall))).scalar_one() == 0


async def test_cost_limit_is_enforced_before_inference(session):
    root, child, claim = await _work(session)
    root_id = root.id
    root.max_cost_usd_nanos = child.max_cost_usd_nanos = 1
    await session.commit()

    class PricedProvider(MockProvider):
        async def plan_completion(self, messages, **kwargs):
            plan = await super().plan_completion(messages, **kwargs)
            return replace(plan, input_rate_usd_nanos=100, output_rate_usd_nanos=200)

        async def complete(self, messages, **kwargs):
            pytest.fail("exhausted cost allowance must not invoke inference")

    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, PricedProvider(), claim)
    root = await session.get(DurableTask, root_id)
    assert root.state == "expired" and "cost budget" in root.stop_reason


async def test_unknown_provider_outcome_retains_reservation_and_cannot_repeat_same_attempt(session):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class TimeoutProvider(MockProvider):
        def __init__(self):
            super().__init__()
            self.calls = 0

        async def complete(self, messages, **kwargs):
            self.calls += 1
            raise TimeoutError("provider may still be generating")

    provider = TimeoutProvider()
    wrapped = TaskModelProvider(provider, sessions=maker, task_id=child_id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    with pytest.raises(TimeoutError):
        await wrapped.complete(MESSAGES)
    await session.rollback()
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.tokens_reserved > 0 and root.tokens_used == 0
    receipt = (await session.execute(select(ModelCall))).scalar_one()
    assert receipt.state == "uncertain" and receipt.actual_input_tokens is None
    wrapped = TaskModelProvider(provider, sessions=maker, task_id=child_id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    with pytest.raises(ModelBudgetUnavailable, match="unresolved"):
        await wrapped.complete(MESSAGES)
    assert provider.calls == 1


async def test_missing_usage_keeps_the_reservation_and_never_releases_a_review(session):
    root, _, claim = await _work(session)
    root_id = root.id

    class MissingUsage(MockProvider):
        async def complete(self, messages, **kwargs):
            return ModelResult(
                text="Usage not provided.", model="mock/primary", finish_reason="stop")

    outcome = await processor.process(session, MissingUsage(), claim)
    root = await session.get(DurableTask, root_id)
    assert outcome["outcome"] == "failed" and "reservation retained" in outcome["reason"]
    assert root.tokens_reserved > 0 and root.tokens_used == 0
    assert (await session.execute(select(func.count()).select_from(HumanReview))).scalar_one() == 0


async def test_usage_overrun_is_recorded_and_stops_the_tree_without_double_settlement(session):
    root, child, claim = await _work(session)
    root_id, child_id = root.id, child.id
    receipt = await model_budget.reserve(
        session, task_id=child_id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="one", input_hash="h", plan=await _plan())
    with pytest.raises(task_service.TaskStateError, match="exceeded"):
        await model_budget.settle(session, receipt.id, _result(output_tokens=21))
    root = await session.get(DurableTask, root_id, populate_existing=True)
    child = await session.get(DurableTask, child_id, populate_existing=True)
    assert root.state == child.state == "expired"
    assert root.tokens_used == 31 and root.tokens_reserved == 0
    with pytest.raises(task_service.TaskStateError):
        await model_budget.settle(session, receipt.id, _result(output_tokens=21))
    await session.refresh(root)
    assert root.tokens_used == 31


async def test_capped_output_is_charged_and_cached_but_not_treated_as_a_complete_reply(session):
    root, child, claim = await _work(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class CappedProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            return replace(self.result(messages, "An incomplete sentence"), finish_reason="length")

    wrapped = TaskModelProvider(CappedProvider(), sessions=maker, task_id=child.id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    with pytest.raises(ModelBudgetUnavailable, match="did not finish normally"):
        await wrapped.complete(MESSAGES)
    await session.refresh(root)
    assert root.tokens_used > 0 and root.tokens_reserved == 0
    receipt = (await session.execute(select(ModelCall))).scalar_one()
    assert receipt.state == "settled" and receipt.finish_reason == "length"
    assert receipt.result_text == "An incomplete sentence"


async def test_structured_retries_reserve_and_account_every_attempt(session):
    root, child, claim = await _work(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Answer(BaseModel):
        answer: str

    class RetryingProvider(MockProvider):
        def __init__(self):
            super().__init__()
            self.calls = 0

        async def complete(self, messages, **kwargs):
            self.calls += 1
            text = "not JSON" if self.calls == 1 else '{"answer":"Confirmed"}'
            return self.result(messages, text)

    provider = RetryingProvider()
    wrapped = TaskModelProvider(provider, sessions=maker, task_id=child.id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    result = await wrapped.complete_structured(MESSAGES, Answer)
    assert result.answer == "Confirmed" and provider.calls == 2
    receipts = (await session.execute(select(ModelCall))).scalars().all()
    assert len(receipts) == 2 and all(r.state == "settled" for r in receipts)
    assert all(r.counted_input_tokens == r.actual_input_tokens for r in receipts)
    await session.refresh(root)
    assert root.tokens_used == sum(r.actual_input_tokens + r.actual_output_tokens for r in receipts)


async def test_failed_structured_generation_keeps_usage_without_unbounded_repair(session):
    root, child, claim = await _work(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Answer(BaseModel):
        answer: str

    class InvalidProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            return self.result(messages, "not JSON")

    wrapped = TaskModelProvider(InvalidProvider(), sessions=maker, task_id=child.id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    with pytest.raises(ValidationError):
        await wrapped.complete_structured(MESSAGES, Answer)
    assert (await session.execute(select(func.count()).select_from(ModelCall))).scalar_one() == 3
    await session.refresh(root)
    assert root.tokens_used > 0 and root.tokens_reserved == 0


async def test_cancellation_does_not_erase_usage_from_a_call_already_in_flight(session):
    root, child, claim = await _work(session)
    root_id, child_id, owner_id = root.id, child.id, root.owner_user_id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "Generated after cancellation.")

    async def run():
        async with maker() as other:
            return await processor.process(other, WaitingProvider(), claim)

    running = asyncio.create_task(run())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        async with maker() as other:
            await task_service.cancel(other, task_id=root_id, owner_user_id=owner_id)
    finally:
        finish.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await asyncio.wait_for(running, timeout=5)
    async with maker() as other:
        current = await other.get(DurableTask, child_id)
        assert current.state == "cancelled" and current.tokens_used > 0
        assert current.tokens_reserved == 0
        receipt = (await other.execute(select(ModelCall))).scalar_one()
        assert receipt.state == "settled" and receipt.usage_source == "test_fixture"
        count = (await other.execute(select(func.count()).select_from(HumanReview))).scalar_one()
        assert count == 0


async def test_output_cap_is_narrowed_to_the_remaining_cost_allowance(session):
    root, child, claim = await _work(session)
    root.max_cost_usd_nanos = child.max_cost_usd_nanos = 1600
    await session.commit()
    reservation = await model_budget.reserve(
        session, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="one", input_hash="h", plan=await _plan())
    assert reservation.plan.max_output_tokens == 3
    assert reservation.plan.reserved_cost_usd_nanos == 1600
    await model_budget.settle(session, reservation.id, _result())
    assert root.cost_accounted_usd_nanos == 1600 and root.cost_reserved_usd_nanos == 0


async def test_revoked_permission_blocks_counting_and_inference_at_wake(session):
    root, _, claim = await _work(session)
    mandate = await session.get(AgentMandate, root.mandate_id)
    mandate.state = "revoked"
    await session.commit()

    class NeverCall(MockProvider):
        async def plan_completion(self, messages, **kwargs):
            pytest.fail("revoked disclosure permission must block provider counting")

        async def complete(self, messages, **kwargs):
            pytest.fail("revoked disclosure permission must block inference")

    outcome = await processor.process(session, NeverCall(), claim)
    assert outcome["outcome"] == "failed" and "permission" in outcome["reason"]
    assert (await session.get(ProcessingJob, claim.job_id)).state == "failed"
    assert (await session.execute(select(func.count()).select_from(ModelCall))).scalar_one() == 0


async def test_revocation_during_generation_keeps_usage_but_blocks_the_result(session):
    root, child, claim = await _work(session)
    child_id, mandate_id = child.id, root.mandate_id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "Generated after permission was withdrawn.")

    async def run():
        async with maker() as other:
            return await processor.process(other, WaitingProvider(), claim)

    running = asyncio.create_task(run())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        async with maker() as other:
            mandate = await other.get(AgentMandate, mandate_id)
            mandate.state = "revoked"
            await other.commit()
    finally:
        finish.set()
    outcome = await asyncio.wait_for(running, timeout=5)
    assert outcome["outcome"] == "failed" and "permission" in outcome["reason"]
    async with maker() as other:
        current = await other.get(DurableTask, child_id)
        assert current.state == "waiting_for_user" and current.tokens_used > 0
        assert current.tokens_reserved == 0
        count = (await other.execute(select(func.count()).select_from(HumanReview))).scalar_one()
        assert count == 0


async def test_review_approval_rechecks_current_disclosure_permission(session):
    root, _, claim = await _work(session)
    outcome = await processor.process(session, MockProvider(), claim)
    review = await session.get(HumanReview, outcome["review_id"])
    reviewer = await session.get(AgentIdentity, review.reviewer_agent_id)
    mandate = await session.get(AgentMandate, root.mandate_id)
    mandate.state = "revoked"
    await session.commit()
    with pytest.raises(task_service.TaskPermissionError):
        await review_service.approve(
            session, review_id=review.id, reviewer_user_id=reviewer.owner_user_id,
            reply_scope=SCOPE, approved_content=review.draft_content)
    await session.refresh(review)
    assert review.state == "pending" and review.sent_message_id is None


async def test_late_settle_after_release_cannot_free_other_calls_holds(session):
    root, child, claim = await _work(session)
    root_id = root.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        first = await model_budget.reserve(
            other, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
            call_key="first", input_hash="h", plan=await _plan())
    async with maker() as other:
        second = await model_budget.reserve(
            other, task_id=child.id, job_id=claim.job_id, lease_token=claim.lease_token,
            call_key="second", input_hash="h2", plan=await _plan())
    async with maker() as other:
        await model_budget.release_unexecuted(other, first.id, error_code="provider_rejected")
    held = (await session.get(DurableTask, root_id, populate_existing=True)).tokens_reserved
    assert held == 30  # only the second call still holds capacity
    async with maker() as other:
        with pytest.raises((model_budget.ModelBudgetUnavailable, task_service.TaskStateError)):
            await model_budget.settle(other, first.id, _result())  # late, duplicate answer
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.tokens_reserved == 30 and root.tokens_used == 0
    assert (await session.get(ModelCall, second.id, populate_existing=True)).state == "reserved"
