"""Cross-task resource quotas, immutable allocations and UTC-day boundaries.

All model plans and usage below are synthetic fixtures, not provider billing
or professional publication evidence.
"""
import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.llm.base import ModelBudgetBusy, ModelBudgetUnavailable
from app.llm.mock_provider import MockProvider
from app.llm.task_provider import TaskModelProvider
from app.models.durable import (
    DurableTask,
    ModelAdmission,
    ModelAllowance,
    ModelCall,
    ModelCallAllowance,
)
from app.models.identity import AgentIdentity, Organisation
from app.models.network import NetworkThread
from app.services import inbox, model_admission, model_allowance, model_budget, task_service
from app.services.durable_step import hash_payload
from app.workers import processor
from tests.conftest import grant_test_mandate, personal_agent, published_professional, requires_pg
from tests.test_model_budget import MESSAGES, _plan, _result

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def allowance_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _limit(monkeypatch, name, value):
    monkeypatch.setenv(name, str(value))
    get_settings.cache_clear()


async def _work(session, *, client=None, professional=None):
    client = client or await personal_agent(session)
    if professional is None:
        _, professional, _, _ = await published_professional(
            session, action_modes={"service_query": "human_required"})
    matter, mandate = await grant_test_mandate(
        session, personal_agent=client, recipients=[professional])
    root = await task_service.coordination_task(session, mandate)
    thread = NetworkThread(initiator_agent_id=client.id, recipient_agent_id=professional.id,
                           matter_id=matter.id)
    session.add(thread)
    await session.commit()
    message = await inbox.send_message(session, authenticated_agent_id=client.id,
        msg=inbox.OutboundMessage(
            thread_id=thread.id, client_message_id="request", recipient_agent_id=professional.id,
            message_type="service_query", purpose="Collect options", payload=mandate.question,
            mandate_id=mandate.id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    return client, professional, root, claim


async def _reserve(session, root_id, claim, *, key="one", plan=None):
    return await model_budget.reserve(
        session, task_id=root_id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key=key, input_hash=f"input-{key}", plan=plan or await _plan())


async def _rows(session, key):
    return list((await session.execute(select(ModelAllowance).where(
        ModelAllowance.scope_key == key,
    ).order_by(ModelAllowance.period_start).execution_options(
        populate_existing=True))).scalars().all())


async def test_separate_tasks_cannot_race_for_the_same_platform_allowance(session, monkeypatch):
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_TOKENS", 30)
    _, _, first, first_claim = await _work(session)
    _, _, second, second_claim = await _work(session)
    first_id, second_id = first.id, second.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def attempt(root_id, claim):
        async with maker() as other:
            try:
                return await _reserve(other, root_id, claim)
            except ModelBudgetBusy as exc:
                return exc

    results = await asyncio.wait_for(asyncio.gather(
        attempt(first_id, first_claim), attempt(second_id, second_claim)), timeout=10)
    assert sum(isinstance(r, model_budget.Reservation) for r in results) == 1
    assert sum(isinstance(r, ModelBudgetBusy) for r in results) == 1
    platform = (await _rows(session, "platform"))[0]
    assert platform.tokens_reserved == 30 and platform.tokens_used == 0
    await session.refresh(first)
    await session.refresh(second)
    assert first.state == second.state == "queued"


async def test_one_client_shares_allowance_across_new_matters_and_recipients(session, monkeypatch):
    _limit(monkeypatch, "MODEL_USER_DAILY_MAX_TOKENS", 30)
    client, _, first, first_claim = await _work(session)
    _, _, second, second_claim = await _work(session, client=client)
    receipt = await _reserve(session, first.id, first_claim)
    await model_budget.settle(session, receipt.id, _result())
    second_receipt = await _reserve(session, second.id, second_claim)
    assert second_receipt.plan.max_output_tokens == 7  # 30 - 13 settled - 10 input
    client_row = (await _rows(session, f"user:{client.owner_user_id}"))[0]
    assert client_row.tokens_used == 13 and client_row.tokens_reserved == 17


async def test_organisation_agents_share_allowance_across_different_clients(session, monkeypatch):
    _limit(monkeypatch, "MODEL_ORGANISATION_DAILY_MAX_TOKENS", 30)
    org = Organisation(name="Synthetic firm", org_type="firm")
    session.add(org)
    await session.flush()
    actors = []
    for name in ("First", "Second"):
        agent = AgentIdentity(agent_type="firm", owner_org_id=org.id, display_name=name)
        session.add(agent)
        actors.append(agent)
    await session.commit()
    _, _, first, first_claim = await _work(session, professional=actors[0])
    _, _, second, second_claim = await _work(session, professional=actors[1])
    await _reserve(session, first.id, first_claim)
    with pytest.raises(ModelBudgetBusy):
        await _reserve(session, second.id, second_claim)
    await session.rollback()
    rows = (await session.execute(select(ModelAllowance).where(
        ModelAllowance.scope_key.like("organisation:%")))).scalars().all()
    assert len(rows) == 1 and rows[0].tokens_reserved == 30


async def test_daily_exhaustion_waits_without_expiring_a_task_or_calling_the_provider(
    session, monkeypatch,
):
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_TOKENS", 13)
    _, _, first, first_claim = await _work(session)
    _, _, second, second_claim = await _work(session)
    receipt = await _reserve(session, first.id, first_claim)
    assert receipt.plan.max_output_tokens == 3
    await model_budget.settle(session, receipt.id, _result())
    second_id = second.id

    class NeverCall(MockProvider):
        async def plan_completion(self, messages, **kwargs):
            pytest.fail("exhausted daily capacity must block provider counting")

        async def complete(self, messages, **kwargs):
            pytest.fail("exhausted daily capacity must block inference")

    outcome = await processor.process(session, NeverCall(), second_claim)
    current = await session.get(DurableTask, second_id, populate_existing=True)
    assert current.state == "waiting_for_user" and not current.cancel_requested
    assert outcome["outcome"] == "failed" and "UTC" in outcome["reason"]
    assert current.tokens_used == current.tokens_reserved == 0


async def test_uncertain_calls_keep_shared_cost_reserved_across_tasks(session, monkeypatch):
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_COST_USD_NANOS", 5000)
    _, _, first, first_claim = await _work(session)
    _, _, second, second_claim = await _work(session)
    receipt = await _reserve(session, first.id, first_claim)
    await model_budget.uncertain(session, receipt.id, error_code="provider_outcome_unknown")
    with pytest.raises(ModelBudgetBusy):
        await _reserve(session, second.id, second_claim)
    await session.rollback()
    platform = (await _rows(session, "platform"))[0]
    assert platform.cost_reserved_usd_nanos == 5000 and platform.cost_accounted_usd_nanos == 0


async def test_settlement_keeps_original_utc_day_and_does_not_credit_the_new_day(
    session,
):
    _, _, root, claim = await _work(session)
    root_id = root.id
    first = await _reserve(session, root_id, claim)
    receipt = await session.get(ModelCall, first.id)
    evidence = await session.get(ModelAdmission, first.id)
    scopes = list((await session.execute(select(ModelAllowance).join(
        ModelCallAllowance, ModelCallAllowance.allowance_id == ModelAllowance.id,
    ).where(ModelCallAllowance.call_id == first.id))).scalars())
    # Synthetic previous-day ledger fixture, not a historical/live execution
    # claim. Keep its proof coherent without replacing the real database clock.
    shift = timedelta(days=1)
    receipt.created_at -= shift
    receipt.rate_expires_at -= shift
    for row in scopes:
        row.period_start -= shift
    receipt.allowance_scope_hash = model_allowance.scope_hash(scopes)
    snapshot = json.loads(evidence.snapshot)
    snapshot["call"] = model_admission.call_payload(receipt)
    for key in ("checked_at", "job_lease_expires_at", "task_lease_expires_at"):
        snapshot[key] = (datetime.fromisoformat(snapshot[key]) - shift).isoformat()
    for row in snapshot["chain"]:
        if row["expires_at"]:
            row["expires_at"] = (datetime.fromisoformat(row["expires_at"]) - shift).isoformat()
    for row in snapshot["scopes"]:
        row["period_start"] = receipt.created_at.astimezone(UTC).date().isoformat()
    evidence.snapshot, evidence.snapshot_hash = json.dumps(snapshot), hash_payload(snapshot)
    await session.commit()
    await model_admission.validate(session, receipt)
    second = await _reserve(session, root_id, claim, key="next")
    current_receipt = await session.get(ModelCall, second.id)
    await model_budget.settle(session, first.id, _result())
    yesterday, today = await _rows(session, "platform")
    assert yesterday.period_start == receipt.created_at.astimezone(UTC).date()
    assert yesterday.tokens_used == 13 and yesterday.tokens_reserved == 0
    assert today.period_start == current_receipt.created_at.astimezone(UTC).date()
    assert today.tokens_used == 0 and today.tokens_reserved == 30
    from app.services.model_call_limits import daily_counts

    counts = await daily_counts(session, [yesterday.id, today.id])
    assert counts[yesterday.id] == counts[today.id] == 1


async def test_account_allocation_does_not_change_with_an_agents_current_owner(session):
    old = Organisation(name="Original firm", org_type="firm")
    new = Organisation(name="Other firm", org_type="firm")
    session.add_all([old, new])
    await session.flush()
    actor = AgentIdentity(agent_type="firm", owner_org_id=old.id, display_name="Firm agent")
    session.add(actor)
    await session.commit()
    _, _, root, claim = await _work(session, professional=actor)
    receipt = await _reserve(session, root.id, claim)
    actor.owner_org_id = new.id
    await session.commit()
    await model_budget.settle(session, receipt.id, _result())
    original = (await _rows(session, f"organisation:{old.id}"))[0]
    assert original.tokens_used == 13 and original.tokens_reserved == 0
    assert await _rows(session, f"organisation:{new.id}") == []


async def test_lowered_daily_limits_cannot_be_raised_by_a_stale_worker(session, monkeypatch):
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_TOKENS", 100)
    _, _, root, claim = await _work(session)
    root_id = root.id
    kwargs = dict(task_id=root_id, job_id=claim.job_id, lease_token=claim.lease_token,
                  call_key="one", input_hash="h")
    assert await model_budget.cached_result(session, **kwargs) is None
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_TOKENS", 0)
    with pytest.raises(ModelBudgetUnavailable):
        await model_budget.cached_result(session, **kwargs)
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_TOKENS", 100)
    with pytest.raises(ModelBudgetUnavailable):
        await _reserve(session, root_id, claim)
    await session.rollback()
    platform = (await _rows(session, "platform"))[0]
    assert platform.max_tokens == 0 and platform.tokens_used == 0


async def test_broken_allocation_keeps_reservations_and_blocks_new_generation(session):
    _, _, root, claim = await _work(session)
    receipt = await _reserve(session, root.id, claim)
    binding = (await session.execute(select(ModelCallAllowance).where(
        ModelCallAllowance.call_id == receipt.id,
    ).limit(1))).scalar_one()
    await session.delete(binding)
    await session.commit()
    for _ in range(2):
        with pytest.raises(model_allowance.AllowanceBindingError):
            await model_budget.settle(session, receipt.id, _result())
    current = await session.get(ModelCall, receipt.id, populate_existing=True)
    assert current.state == "uncertain" and current.allowance_status == "unassigned"
    assert current.actual_input_tokens == 10 and current.actual_output_tokens == 3
    platform = (await _rows(session, "platform"))[0]
    assert platform.tokens_reserved == 30 and platform.tokens_used == 0
    # An unrelated user is unaffected; the owner of the broken call fails closed.
    _, _, another, another_claim = await _work(session)
    await _reserve(session, another.id, another_claim, key="unrelated")
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    wrapped = TaskModelProvider(MockProvider(), sessions=maker, task_id=root.id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    with pytest.raises(ModelBudgetUnavailable, match="reconciliation"):
        await wrapped.complete(MESSAGES)


async def test_settlement_is_idempotent_for_every_shared_scope(session):
    client, professional, root, claim = await _work(session)
    receipt = await _reserve(session, root.id, claim)
    await model_budget.settle(session, receipt.id, _result())
    await model_budget.settle(session, receipt.id, _result())
    rows = (await session.execute(select(ModelAllowance))).scalars().all()
    assert {r.scope_key for r in rows} == {
        "platform", f"user:{client.owner_user_id}", f"user:{professional.owner_user_id}",
    }
    assert all(r.tokens_used == 13 and r.tokens_reserved == 0 for r in rows)
    assert all(r.cost_accounted_usd_nanos == 1600 and r.cost_reserved_usd_nanos == 0 for r in rows)


async def test_one_account_is_not_counted_twice_when_it_holds_both_roles(session):
    client = await personal_agent(session)
    actor = AgentIdentity(agent_type="firm", owner_user_id=client.owner_user_id,
                          display_name="A separate professional identity")
    session.add(actor)
    await session.commit()
    _, _, root, claim = await _work(session, client=client, professional=actor)
    receipt = await _reserve(session, root.id, claim)
    await model_budget.settle(session, receipt.id, _result())
    rows = (await session.execute(select(ModelAllowance))).scalars().all()
    assert {r.scope_key for r in rows} == {"platform", f"user:{client.owner_user_id}"}
    assert all(r.tokens_used == 13 and r.tokens_reserved == 0 for r in rows)


async def test_cache_replay_does_not_consume_more_daily_capacity(session, monkeypatch):
    _, _, root, claim = await _work(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    wrapped = TaskModelProvider(MockProvider(), sessions=maker, task_id=root.id,
                                job_id=claim.job_id, lease_token=claim.lease_token)
    original = await wrapped.complete(MESSAGES)
    # The artifact already exists; a zero allowance must not provoke a new call.
    _limit(monkeypatch, "MODEL_PLATFORM_DAILY_MAX_TOKENS", 0)
    again = TaskModelProvider(MockProvider(), sessions=maker, task_id=root.id,
                              job_id=claim.job_id, lease_token=claim.lease_token)
    replay = await again.complete(MESSAGES)
    assert original.text == replay.text
    row = (await _rows(session, "platform"))[0]
    assert row.tokens_used == original.input_tokens + original.output_tokens
