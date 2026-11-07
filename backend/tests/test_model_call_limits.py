"""Admission-count limits are separate from billed usage and execution authority."""

import asyncio
import json

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.auth import Principal
from app.core.config import get_settings
from app.llm.base import ModelBudgetUnavailable
from app.llm.mock_provider import MockProvider
from app.llm.task_provider import TaskModelProvider
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelBudgetPolicyVersion,
    ModelCall,
    ModelCallBudgetPolicy,
    ProcessingJob,
)
from app.models.identity import AgentIdentity, User
from app.models.network import AgentMandate, AgentMessage, MandatePreview
from app.services import budget_policy, mandate_service, model_admission, model_budget, task_service
from app.services import model_call_limits as limits
from app.services import model_reconciliation as usage
from app.services.authority import PERM_MANAGE_BUDGET
from app.services.durable_step import hash_payload
from app.workers import processor
from tests.conftest import personal_agent, published_professional, requires_pg
from tests.test_mandate_service import _matter_with_jurisdiction
from tests.test_model_allowance import _limit, _work
from tests.test_model_budget import MESSAGES, _plan, _result
from tests.test_model_budget import _work as branch_work
from tests.test_model_reconciliation import _command, _pending
from tests.test_owner_model_budget import body, organisation

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def reserve(session, root_id, claim, key="one"):
    return await model_budget.reserve(
        session,
        task_id=root_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key=key,
        input_hash="input-" + key,
        plan=await _plan(),
    )


async def principal(session, owner_id):
    user = await session.get(User, owner_id)
    return Principal(user.id, user.auth_subject)


async def preview(session, max_calls=3):
    client = await personal_agent(session)
    _, professional, _, _ = await published_professional(
        session,
        action_modes={"service_query": "human_required"},
    )
    matter = await _matter_with_jurisdiction(session, client.owner_user_id)
    kwargs = dict(
        user_id=client.owner_user_id,
        grantee_agent_id=client.id,
        matter_id=matter.id,
        goal="Collect options",
        question="Do you handle this?",
        recipient_agent_ids=[professional.id],
        message_types=["service_query"],
        requested_fact_keys=[],
        max_messages=6,
        max_hop_depth=0,
        max_model_calls=max_calls,
    )
    return client.owner_user_id, kwargs, await mandate_service.create_preview(session, **kwargs)


async def test_call_limit_is_part_of_preview_hash_and_exact_grant(session):
    owner_id, kwargs, first = await preview(session)
    second = await mandate_service.create_preview(session, **{**kwargs, "max_model_calls": 4})
    assert first.preview_hash != second.preview_hash
    grant = await mandate_service.grant_from_preview(
        session, user_id=owner_id, preview_hash=first.preview_hash
    )
    task = await session.scalar(select(DurableTask).where(DurableTask.mandate_id == grant.id))
    assert grant.max_model_calls == task.max_model_calls == first.max_model_calls == 3


async def test_changed_or_legacy_preview_cannot_silently_grant_a_call_allowance(session):
    owner_id, _, package = await preview(session)
    record = await session.scalar(
        select(MandatePreview).where(MandatePreview.preview_hash == package.preview_hash)
    )
    record.max_model_calls = 4
    record_id = record.id
    await session.commit()
    with pytest.raises(mandate_service.StalePreviewError):
        await mandate_service.grant_from_preview(
            session, user_id=owner_id, preview_hash=package.preview_hash
        )
    record = await session.get(MandatePreview, record_id)
    record.max_model_calls = None
    await session.commit()
    with pytest.raises(mandate_service.StalePreviewError, match="new preview"):
        await mandate_service.grant_from_preview(
            session, user_id=owner_id, preview_hash=package.preview_hash
        )
    assert await count(session, AgentMandate) == 0


async def test_child_cannot_enlarge_explicit_parent_call_allowance(session):
    client = await personal_agent(session)
    root = await task_service.create(
        session,
        owner_user_id=client.owner_user_id,
        agent_id=client.id,
        matter_id=None,
        goal="Root",
        max_hop_depth=2,
        max_model_calls=1,
    )
    child = await task_service.create(
        session,
        owner_user_id=client.owner_user_id,
        agent_id=client.id,
        matter_id=None,
        goal="Child",
        parent_task_id=root.id,
        max_hop_depth=1,
    )
    assert child.max_model_calls == 1
    with pytest.raises(task_service.TaskStateError, match="model-call allowance"):
        await task_service.create(
            session,
            owner_user_id=client.owner_user_id,
            agent_id=client.id,
            matter_id=None,
            goal="Larger child",
            parent_task_id=root.id,
            max_hop_depth=1,
            max_model_calls=2,
        )


async def test_legacy_grant_stays_unknown_and_server_guard_still_blocks_unbounded_calls(
    session,
    monkeypatch,
):
    _limit(monkeypatch, "TASK_DEFAULT_MAX_MODEL_CALLS", 1)
    _, _, root, claim = await _work(session)
    root_id = root.id
    assert root.max_model_calls is None
    first = await reserve(session, root_id, claim)
    await model_budget.settle(session, first.id, _result())
    with pytest.raises(task_service.TaskLimitError, match="model-call budget"):
        await reserve(session, root_id, claim, "two")
    assert (await session.get(DurableTask, root_id)).max_model_calls is None
    assert await count(session, ModelCall) == 1


async def test_zero_task_call_limit_stops_before_counting_and_without_manual_cancel(session):
    root, child, claim = await branch_work(session)
    child_id = child.id
    child.max_model_calls = 0
    await session.commit()

    class MustNotCount(MockProvider):
        async def plan_completion(self, *args, **kwargs):
            pytest.fail("zero call grant must stop the worker before counting")

    with pytest.raises(processor.StaleJobLeaseError, match="model-call budget"):
        await processor.process(session, MustNotCount(), claim)
    child = await session.get(DurableTask, child_id, populate_existing=True)
    assert child.state == "expired" and not child.cancel_requested
    assert "model-call budget" in child.stop_reason
    assert await count(session, ModelCall) == 0


async def test_call_exhaustion_does_not_prevent_reusing_an_accounted_result(session):
    _, _, root, claim = await _work(session)
    root_id = root.id
    root.max_model_calls = 1
    await session.commit()
    first = await reserve(session, root_id, claim)
    await model_budget.settle(session, first.id, _result())
    cached = await model_budget.cached_result(
        session,
        task_id=root_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key="one",
        input_hash="input-one",
    )
    assert cached is not None and cached.text == _result().text
    await session.commit()
    with pytest.raises(task_service.TaskLimitError):
        await reserve(session, root_id, claim, "two")
    assert await limits.task_count(session, root_id) == 1


async def test_sibling_branches_share_parent_admission_count(session):
    root, child, claim = await branch_work(session)
    root_id, child_id = root.id, child.id
    root.max_model_calls = 1
    sibling = await task_service.create(
        session,
        owner_user_id=child.owner_user_id,
        agent_id=child.agent_id,
        matter_id=child.matter_id,
        parent_task_id=root_id,
        goal="Sibling",
        max_hop_depth=1,
        max_messages=2,
        recipient_agent_id=child.recipient_agent_id,
    )
    job = await session.get(ProcessingJob, claim.job_id)
    origin = await session.get(AgentMessage, job.message_id)
    message = AgentMessage(
        thread_id=origin.thread_id,
        client_message_id="sibling",
        sender_agent_id=origin.sender_agent_id,
        recipient_agent_id=origin.recipient_agent_id,
        task_id=sibling.id,
        message_type=origin.message_type,
        purpose=origin.purpose,
        payload=origin.payload,
        payload_hash=origin.payload_hash,
        mandate_id=origin.mandate_id,
    )
    session.add(message)
    await session.flush()
    second_job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    second_claim = await processor.claim_job(session, second_job.id)
    sibling_id = sibling.id
    await reserve(session, child_id, claim)
    with pytest.raises(task_service.TaskLimitError) as stopped:
        await reserve(session, sibling_id, second_claim)
    assert stopped.value.task_id == root_id
    assert await limits.task_count(session, root_id) == 1
    assert await limits.task_count(session, sibling_id) == 0


async def test_concurrent_distinct_tasks_cannot_overdraw_platform_call_count(session, monkeypatch):
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_CALLS", 1)
    _, _, first, first_claim = await _work(session)
    _, _, second, second_claim = await _work(session)
    ids = first.id, second.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def attempt(task_id, claim):
        async with maker() as other:
            try:
                return await reserve(other, task_id, claim)
            except ModelBudgetUnavailable as exc:
                return exc

    results = await asyncio.wait_for(
        asyncio.gather(attempt(ids[0], first_claim), attempt(ids[1], second_claim)), timeout=15
    )
    assert sum(isinstance(row, model_budget.Reservation) for row in results) == 1
    assert sum(isinstance(row, ModelBudgetUnavailable) for row in results) == 1
    assert await count(session, ModelCall) == 1


async def test_owner_call_policy_binds_real_admission_and_reports_ledger_counts(session):
    client, _, root, claim = await _work(session)
    root_id = root.id
    actor = await principal(session, client.owner_user_id)
    command = body(tokens=100, cost=50000).model_copy(update={"max_model_calls": 1})
    version = await budget_policy.save(session, actor, command)
    version_id = version.id
    assert json.loads(version.policy_snapshot)["schema"] == "owner-model-budget-v2"
    first = await reserve(session, root_id, claim)
    link = (await session.execute(select(ModelCallBudgetPolicy))).scalar_one()
    assert link.max_model_calls == 1 and link.policy_version_id == version_id
    assert json.loads(link.snapshot)["schema"] == "owner-budget-admission-v2"
    await model_admission.validate(session, await session.get(ModelCall, first.id))
    await model_budget.uncertain(session, first.id, error_code="fixture_timeout")
    view = await budget_policy.inspect(session, actor)
    assert view["today"]["model_calls_admitted"] == 1
    assert view["today"]["model_calls_available"] == 0
    assert "no-execution" in view["model_call_basis"]
    with pytest.raises(ModelBudgetUnavailable):
        await reserve(session, root_id, claim, "two")


async def test_owner_can_raise_call_ceiling_without_enlarging_the_task_grant(session):
    client, _, root, claim = await _work(session)
    root_id = root.id
    root.max_model_calls = 1
    await session.commit()
    actor = await principal(session, client.owner_user_id)
    await budget_policy.save(session, actor, body().model_copy(update={"max_model_calls": 1}))
    first = await reserve(session, root_id, claim)
    await model_budget.settle(session, first.id, _result())
    await budget_policy.save(
        session,
        actor,
        body(revision=1, operation="raise").model_copy(update={"max_model_calls": 2}),
    )
    with pytest.raises(task_service.TaskLimitError):
        await reserve(session, root_id, claim, "two")
    assert (await session.get(DurableTask, root_id)).max_model_calls == 1


async def test_call_limit_lowered_during_provider_counting_is_rechecked(session):
    client, _, root, claim = await _work(session)
    root_id = root.id
    actor = await principal(session, client.owner_user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Changing(MockProvider):
        async def plan_completion(self, *args, **kwargs):
            async with maker() as other:
                await budget_policy.save(
                    other, actor, body().model_copy(update={"max_model_calls": 0})
                )
            return await super().plan_completion(*args, **kwargs)

        async def complete(self, *args, **kwargs):
            pytest.fail("the paid model cannot pass a newer zero-call instruction")

    provider = TaskModelProvider(
        Changing(),
        sessions=maker,
        task_id=root_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
    )
    with pytest.raises(ModelBudgetUnavailable):
        await provider.complete(MESSAGES)
    assert await count(session, ModelCall) == 0


async def test_organisation_call_limit_is_shared_by_agents_for_different_clients(session):
    actor, org_id, _ = await organisation(session, permissions=PERM_MANAGE_BUDGET)
    agents = [
        AgentIdentity(agent_type="firm", owner_org_id=org_id, display_name=name)
        for name in ("One", "Two")
    ]
    session.add_all(agents)
    await session.commit()
    _, _, first, first_claim = await _work(session, professional=agents[0])
    _, _, second, second_claim = await _work(session, professional=agents[1])
    first_id, second_id = first.id, second.id
    await budget_policy.save(
        session, actor, body().model_copy(update={"max_model_calls": 1}), organisation_id=org_id
    )
    await reserve(session, first_id, first_claim)
    with pytest.raises(ModelBudgetUnavailable):
        await reserve(session, second_id, second_claim)
    view = await budget_policy.inspect(session, actor, organisation_id=org_id)
    assert view["today"]["model_calls_admitted"] == 1


async def test_stale_worker_cannot_raise_the_daily_frozen_call_ceiling(session, monkeypatch):
    _limit(monkeypatch, "MODEL_USER_DAILY_MAX_CALLS", 1)
    client, _, root, claim = await _work(session)
    root_id = root.id
    owner_id = client.owner_user_id
    first = await reserve(session, root_id, claim)
    await model_budget.settle(session, first.id, _result())
    _limit(monkeypatch, "MODEL_USER_DAILY_MAX_CALLS", 10)
    with pytest.raises(ModelBudgetUnavailable):
        await reserve(session, root_id, claim, "two")
    actor = await principal(session, owner_id)
    view = await budget_policy.inspect(session, actor)
    assert view["today"]["max_model_calls"] == 1
    assert view["platform_ceiling"]["max_model_calls"] == 10


@pytest.mark.parametrize("scope", ["PLATFORM", "USER", "ORGANISATION"])
async def test_zero_daily_call_ceiling_blocks_provider_counting(session, monkeypatch, scope):
    _limit(monkeypatch, f"MODEL_{scope}_DAILY_MAX_CALLS", 0)
    professional = None
    if scope == "ORGANISATION":
        _, org_id, _ = await organisation(session)
        professional = AgentIdentity(agent_type="firm", owner_org_id=org_id, display_name="Firm")
        session.add(professional)
        await session.commit()
    _, _, root, claim = await _work(session, professional=professional)
    root_id = root.id

    class MustNotCount(MockProvider):
        async def plan_completion(self, *args, **kwargs):
            pytest.fail("a zero daily call ceiling must block provider counting")

    provider = TaskModelProvider(
        MustNotCount(),
        sessions=async_sessionmaker(session.bind, expire_on_commit=False),
        task_id=root_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
    )
    with pytest.raises(ModelBudgetUnavailable):
        await provider.complete(MESSAGES)
    assert await count(session, ModelCall) == 0


async def test_no_execution_resolution_does_not_refund_an_admission_attempt(session):
    root_id, task_id, _, call_id, actor = await _pending(session)
    command = await _command(session, call_id, actor, outcome="no_execution")
    await usage.resolve(session, call_id, actor, command)
    assert (
        await limits.task_count(session, root_id) == await limits.task_count(session, task_id) == 1
    )
    rows = list((await session.execute(select(ModelAllowance))).scalars())
    counts = await limits.daily_counts(session, [row.id for row in rows])
    assert all(counts[row.id] == 1 for row in rows)
    assert all(row.tokens_used == row.tokens_reserved == 0 for row in rows)


async def test_v1_policy_replay_keeps_its_original_hash_and_no_invented_call_approval(session):
    client = await personal_agent(session)
    actor = await principal(session, client.owner_user_id)
    command = body()
    record = await budget_policy.save(session, actor, command)
    record_id, original = record.id, record.policy_snapshot
    assert record.max_model_calls is None
    assert json.loads(original)["schema"] == "owner-model-budget-v1"
    old_body = command.model_dump(exclude_none=True)
    assert "max_model_calls" not in old_body and record.request_hash == hash_payload(old_body)
    replay = await budget_policy.save(session, actor, command)
    assert replay.id == record_id and replay.policy_snapshot == original
    assert await count(session, ModelBudgetPolicyVersion) == 1


@pytest.mark.parametrize("calls", [True, -1, 1000001])
def test_call_instructions_are_strict_and_bounded(calls):
    with pytest.raises(ValidationError):
        budget_policy.BudgetCommand(**{**body().model_dump(), "max_model_calls": calls})
