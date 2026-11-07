"""Owner limits are real admission gates, not payment or task-authority grants."""

import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.auth import Principal
from app.db.session import get_session
from app.llm.base import ModelBudgetBusy, ModelBudgetUnavailable
from app.llm.mock_provider import MockProvider
from app.llm.task_provider import TaskModelProvider
from app.main import create_app
from app.models.durable import (
    DurableTask,
    ModelAllowance,
    ModelBudgetPolicy,
    ModelBudgetPolicyVersion,
    ModelCall,
    ModelCallBudgetPolicy,
)
from app.models.identity import AgentIdentity, Membership, Organisation, User
from app.services import budget_policy as policies
from app.services import model_budget
from app.services.authority import PERM_MANAGE_BUDGET
from app.services.durable_step import hash_payload
from app.workers import processor
from tests.conftest import auth_headers, personal_agent, requires_pg
from tests.test_model_allowance import _work
from tests.test_model_budget import MESSAGES, _plan, _result

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def principal_for(session, user_id):
    user = await session.get(User, user_id)
    return Principal(user.id, user.auth_subject)


def body(*, revision=0, operation="budget-one", tokens=30, cost=5000):
    return policies.BudgetCommand(
        client_operation_id=operation,
        expected_revision=revision,
        max_tokens=tokens,
        max_cost_usd_nanos=cost,
    )


async def reserve(session, root_id, claim, *, key="one"):
    return await model_budget.reserve(
        session,
        task_id=root_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        call_key=key,
        input_hash="input-" + key,
        plan=await _plan(),
    )


async def work(session):
    client, professional, root, claim = await _work(session)
    principal = await principal_for(session, client.owner_user_id)
    return root.id, claim, principal, professional.id


async def test_default_view_is_read_only_and_does_not_invent_owner_approval(session):
    client = await personal_agent(session)
    principal = await principal_for(session, client.owner_user_id)
    view = await policies.inspect(session, principal)
    assert view["revision"] == 0 and view["policy"] is None and view["grants_execution"] is False
    assert "not an invoice" in view["cost_basis"]
    assert (
        await count(session, ModelBudgetPolicy)
        == await count(session, ModelBudgetPolicyVersion)
        == 0
    )
    assert await count(session, ModelAllowance) == 0


async def test_versioned_changes_replay_the_saved_instruction_and_keep_current_policy(session):
    client = await personal_agent(session)
    principal = await principal_for(session, client.owner_user_id)
    first_body = body()
    first = await policies.save(session, principal, first_body)
    first_id = first.id
    assert json.loads(first.policy_snapshot)["grants_execution"] is False
    assert hash_payload(json.loads(first.authority_snapshot)) == first.authority_hash
    second = await policies.save(
        session, principal, body(revision=1, operation="budget-two", tokens=60)
    )
    second_id = second.id
    assert (await policies.save(session, principal, first_body)).id == first_id
    view = await policies.inspect(session, principal)
    assert view["revision"] == 2 and view["policy"]["id"] == second_id
    assert view["today"]["max_tokens"] == 60
    page = await policies.history(session, principal, limit=1)
    rest = await policies.history(session, principal, after_revision=page[0]["revision"])
    assert [row["revision"] for row in [*page, *rest]] == [1, 2]
    with pytest.raises(policies.BudgetPolicyConflict, match="differs"):
        await policies.save(session, principal, first_body.model_copy(update={"max_tokens": 40}))


async def test_real_reservation_uses_owner_limits_and_records_the_exact_admission_version(session):
    root_id, claim, principal, _ = await work(session)
    record = await policies.save(session, principal, body(tokens=15))
    version_id = record.id
    task = await session.get(DurableTask, root_id)
    task_cap = task.max_tokens
    admission = await reserve(session, root_id, claim)
    assert admission.plan.max_output_tokens == 5
    evidence = (await session.execute(select(ModelCallBudgetPolicy))).scalar_one()
    assert (
        evidence.policy_version_id == version_id
        and evidence.scope_key == "user:" + principal.user_id
    )
    assert (
        evidence.max_tokens == 15
        and hash_payload(json.loads(evidence.snapshot)) == evidence.snapshot_hash
    )
    assert json.loads(evidence.snapshot)["grants_execution"] is False
    quota = await session.scalar(
        select(ModelAllowance).where(ModelAllowance.scope_key == evidence.scope_key)
    )
    assert quota.max_tokens > 15  # Platform ceilings are not overwritten by owner settings.
    assert (await session.get(DurableTask, root_id)).max_tokens == task_cap
    view = await policies.inspect(session, principal)
    assert view["today"]["tokens_reserved"] == 15 and view["today"]["tokens_available"] == 0
    assert "task_id" not in str(view) and "matter_id" not in str(view)


async def test_owner_cost_limit_caps_output_and_keeps_outstanding_reservations(session):
    root_id, claim, principal, _ = await work(session)
    await policies.save(session, principal, body(tokens=100, cost=1200))
    first = await reserve(session, root_id, claim)
    assert first.plan.max_output_tokens == 1
    with pytest.raises(ModelBudgetBusy):
        await reserve(session, root_id, claim, key="two")
    await session.rollback()
    await model_budget.settle(session, first.id, _result(input_tokens=10, output_tokens=1))
    with pytest.raises(ModelBudgetUnavailable):
        await reserve(session, root_id, claim, key="two")
    assert await count(session, ModelCall) == 1


async def test_owner_can_raise_its_cap_within_platform_and_original_task_limits(session):
    root_id, claim, principal, _ = await work(session)
    first_policy = await policies.save(session, principal, body(tokens=15))
    first_version = first_policy.id
    before = (await session.get(DurableTask, root_id)).max_tokens
    first = await reserve(session, root_id, claim)
    await model_budget.settle(session, first.id, _result())
    second_policy = await policies.save(
        session, principal, body(revision=1, operation="raise", tokens=100, cost=20000)
    )
    second_version = second_policy.id
    second = await reserve(session, root_id, claim, key="two")
    assert second.plan.max_output_tokens == 20
    references = list((await session.execute(select(ModelCallBudgetPolicy))).scalars())
    assert {row.policy_version_id for row in references} == {first_version, second_version}
    assert (await session.get(DurableTask, root_id)).max_tokens == before


async def test_zero_owner_tokens_prevents_counting_or_generation(session):
    root_id, claim, principal, _ = await work(session)
    await policies.save(session, principal, body(tokens=0))

    class MustNotCount(MockProvider):
        async def plan_completion(self, *args, **kwargs):
            pytest.fail("disabled model spending must be checked before provider counting")

    provider = TaskModelProvider(
        MustNotCount(),
        sessions=async_sessionmaker(session.bind, expire_on_commit=False),
        task_id=root_id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
    )
    with pytest.raises(ModelBudgetUnavailable):
        await provider.complete(MESSAGES)
    assert await count(session, ModelCall) == await count(session, ModelCallBudgetPolicy) == 0


async def test_owner_exhaustion_puts_running_work_into_waiting_without_manual_cancel(session):
    root_id, claim, principal, _ = await work(session)
    await policies.save(session, principal, body(tokens=0))

    class MustNotCount(MockProvider):
        async def plan_completion(self, *args, **kwargs):
            pytest.fail("a zero owner allowance must stop the worker before model counting")

    outcome = await processor.process(session, MustNotCount(), claim)
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.state == "waiting_for_user" and not root.cancel_requested
    assert outcome["outcome"] == "failed" and "UTC" in outcome["reason"]
    assert root.tokens_used == root.tokens_reserved == 0
    assert await count(session, ModelCall) == 0


async def test_owner_limit_is_shared_by_separate_matters_and_recipients(session):
    client, _, first, first_claim = await _work(session)
    _, _, second, second_claim = await _work(session, client=client)
    first_id, second_id = first.id, second.id
    principal = await principal_for(session, client.owner_user_id)
    await policies.save(session, principal, body(tokens=30))
    receipt = await reserve(session, first_id, first_claim)
    await model_budget.settle(session, receipt.id, _result())
    following = await reserve(session, second_id, second_claim)
    assert following.plan.max_output_tokens == 7  # 30 - 13 settled - 10 input.
    view = await policies.inspect(session, principal)
    assert view["today"]["tokens_used"] == 13 and view["today"]["tokens_reserved"] == 17


async def test_owner_raise_cannot_relax_a_frozen_platform_daily_ceiling(session, monkeypatch):
    from tests.test_model_allowance import _limit

    _limit(monkeypatch, "MODEL_USER_DAILY_MAX_TOKENS", 15)
    try:
        root_id, claim, principal, _ = await work(session)
        with pytest.raises(policies.BudgetPolicyConflict, match="platform ceiling"):
            await policies.save(session, principal, body(tokens=16))
        await policies.save(session, principal, body(tokens=15))
        first = await reserve(session, root_id, claim)
        assert first.plan.max_output_tokens == 5
        await model_budget.settle(session, first.id, _result())
        _limit(monkeypatch, "MODEL_USER_DAILY_MAX_TOKENS", 100)
        await policies.save(session, principal, body(revision=1, operation="raise", tokens=100))
        view = await policies.inspect(session, principal)
        assert view["platform_ceiling"]["max_tokens"] == 100
        assert view["today"]["max_tokens"] == 15 and view["today"]["tokens_available"] == 2
        with pytest.raises(ModelBudgetUnavailable):
            await reserve(session, root_id, claim, key="two")
    finally:
        from app.core.config import get_settings

        get_settings.cache_clear()


async def test_a_limit_changed_during_counting_is_rechecked_before_paid_admission(session):
    root_id, claim, principal, _ = await work(session)
    await policies.save(session, principal, body(tokens=100))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Changing(MockProvider):
        async def plan_completion(self, *args, **kwargs):
            async with maker() as owner:
                await policies.save(owner, principal, body(revision=1, operation="stop", tokens=0))
            return await super().plan_completion(*args, **kwargs)

        async def complete(self, *args, **kwargs):
            pytest.fail("the paid call must not pass a newer owner restriction")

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


async def test_lowering_a_limit_keeps_paid_usage_and_known_cached_results(session):
    root_id, claim, principal, _ = await work(session)
    await policies.save(session, principal, body(tokens=100))
    first = await reserve(session, root_id, claim)
    await policies.save(session, principal, body(revision=1, operation="stop", tokens=0))
    view = await policies.inspect(session, principal)
    assert view["today"]["tokens_reserved"] == 30 and view["today"]["tokens_available"] == 0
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
    with pytest.raises(ModelBudgetUnavailable):
        await reserve(session, root_id, claim, key="two")
    assert await count(session, ModelCall) == 1


async def test_concurrent_exact_policy_changes_have_one_saved_version(session):
    client = await personal_agent(session)
    principal = await principal_for(session, client.owner_user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    command = body()

    async def write():
        async with maker() as other:
            return (await policies.save(other, principal, command)).id

    first, second = await asyncio.wait_for(asyncio.gather(write(), write()), timeout=15)
    assert first == second and await count(session, ModelBudgetPolicyVersion) == 1


async def test_competing_expected_revisions_do_not_overwrite_an_owner_choice(session):
    client = await personal_agent(session)
    principal = await principal_for(session, client.owner_user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def write(operation):
        async with maker() as other:
            try:
                return (await policies.save(other, principal, body(operation=operation))).id
            except policies.BudgetPolicyConflict as exc:
                return exc

    result = await asyncio.wait_for(asyncio.gather(write("one"), write("two")), timeout=15)
    assert sum(isinstance(row, str) for row in result) == 1
    assert sum(isinstance(row, policies.BudgetPolicyConflict) for row in result) == 1
    assert await count(session, ModelBudgetPolicyVersion) == 1


@pytest.mark.parametrize("has_policy", [False, True])
async def test_owner_update_serialises_after_an_already_admitted_reservation(
    session, monkeypatch, has_policy
):
    root_id, claim, principal, _ = await work(session)
    first_id = None
    if has_policy:
        first = await policies.save(session, principal, body(tokens=100))
        first_id = first.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    entered, release, stopping = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original_bind, original_lock = policies.bind_call, policies.lock_scopes

    async def wait_before_commit(*args, **kwargs):
        await original_bind(*args, **kwargs)
        entered.set()
        await release.wait()

    async def observe_lock(*args, **kwargs):
        if not kwargs["shared"]:
            stopping.set()
        await original_lock(*args, **kwargs)

    monkeypatch.setattr(policies, "bind_call", wait_before_commit)
    monkeypatch.setattr(policies, "lock_scopes", observe_lock)

    async def admit():
        async with maker() as other:
            return await reserve(other, root_id, claim)

    async def stop():
        async with maker() as other:
            return await policies.save(
                other, principal, body(revision=int(has_policy), operation="stop", tokens=0)
            )

    admitted = asyncio.create_task(admit())
    await asyncio.wait_for(entered.wait(), timeout=10)
    changed = asyncio.create_task(stop())
    await asyncio.wait_for(stopping.wait(), timeout=10)
    assert not changed.done()
    release.set()
    await asyncio.wait_for(asyncio.gather(admitted, changed), timeout=15)
    evidence = (await session.execute(select(ModelCallBudgetPolicy))).scalar_one_or_none()
    if has_policy:
        assert evidence is not None and evidence.policy_version_id == first_id
    else:
        assert evidence is None  # No retroactive owner approval for the earlier call.
    view = await policies.inspect(session, principal)
    assert view["today"]["max_tokens"] == 0 and view["today"]["tokens_reserved"] == 30


async def organisation(session, *, permissions="review,publish"):
    user = User(auth_subject="budget_staff", display_name="Finance fixture")
    org = Organisation(name="Fixture firm", org_type="firm")
    session.add_all([user, org])
    await session.flush()
    membership = Membership(
        user_id=user.id, organisation_id=org.id, role="admin", permissions=permissions
    )
    session.add(membership)
    await session.commit()
    return Principal(user.id, user.auth_subject), org.id, membership.id


async def test_organisation_budget_requires_explicit_permission_not_role_or_operator_flag(session):
    principal, org_id, membership_id = await organisation(session)
    with pytest.raises(policies.BudgetPolicyAccessError):
        await policies.inspect(session, principal, organisation_id=org_id)
    operator = Principal(principal.user_id, principal.auth_subject, is_operator=True)
    with pytest.raises(policies.BudgetPolicyAccessError):
        await policies.save(session, operator, body(), organisation_id=org_id)
    membership = await session.get(Membership, membership_id)
    membership.permissions += ", " + PERM_MANAGE_BUDGET
    await session.commit()
    record = await policies.save(session, principal, body(), organisation_id=org_id)
    assert record.scope_key == "organisation:" + org_id
    assert json.loads(record.authority_snapshot)["permission"] == PERM_MANAGE_BUDGET


async def test_revoked_membership_cannot_replay_or_read_old_budget_authority(session):
    principal, org_id, membership_id = await organisation(session, permissions=PERM_MANAGE_BUDGET)
    command = body()
    await policies.save(session, principal, command, organisation_id=org_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        membership = await other.get(Membership, membership_id)
        membership.status = "revoked"
        await other.commit()
    with pytest.raises(policies.BudgetPolicyAccessError):
        await policies.save(session, principal, command, organisation_id=org_id)
    with pytest.raises(policies.BudgetPolicyAccessError):
        await policies.history(session, principal, organisation_id=org_id)
    assert await count(session, ModelBudgetPolicyVersion) == 1


async def test_organisation_policy_limits_calls_across_agents_and_different_clients(session):
    principal, org_id, _ = await organisation(session, permissions=PERM_MANAGE_BUDGET)
    agents = [
        AgentIdentity(agent_type="firm", owner_org_id=org_id, display_name=name)
        for name in ("First", "Second")
    ]
    session.add_all(agents)
    await session.commit()
    _, _, first, first_claim = await _work(session, professional=agents[0])
    _, _, second, second_claim = await _work(session, professional=agents[1])
    first_id, second_id = first.id, second.id
    version = await policies.save(session, principal, body(tokens=30), organisation_id=org_id)
    version_id = version.id
    admission = await reserve(session, first_id, first_claim)
    with pytest.raises(ModelBudgetBusy):
        await reserve(session, second_id, second_claim)
    await session.rollback()
    await model_budget.settle(session, admission.id, _result())
    following = await reserve(session, second_id, second_claim)
    assert following.plan.max_output_tokens == 7
    references = list((await session.execute(select(ModelCallBudgetPolicy))).scalars())
    assert len(references) == 2
    assert all(row.scope_key == "organisation:" + org_id for row in references)
    assert {row.policy_version_id for row in references} == {version_id}
    view = await policies.inspect(session, principal, organisation_id=org_id)
    assert view["today"]["tokens_used"] == 13 and view["today"]["tokens_reserved"] == 17


async def test_corrupt_owner_policy_blocks_new_model_admission(session):
    root_id, claim, principal, _ = await work(session)
    record = await policies.save(session, principal, body())
    record.policy_snapshot = "{}"
    await session.commit()
    with pytest.raises(ModelBudgetUnavailable, match="evidence requires investigation"):
        await reserve(session, root_id, claim)
    assert await count(session, ModelCall) == await count(session, ModelCallBudgetPolicy) == 0


async def test_policy_write_failure_and_unrelated_edits_cannot_commit(session, monkeypatch):
    client = await personal_agent(session)
    principal = await principal_for(session, client.owner_user_id)
    original = session.commit

    async def crash():
        await session.flush()
        raise RuntimeError("synthetic owner-budget commit failure")

    monkeypatch.setattr(session, "commit", crash)
    with pytest.raises(RuntimeError, match="synthetic owner-budget"):
        await policies.save(session, principal, body())
    assert (
        await count(session, ModelBudgetPolicy)
        == await count(session, ModelBudgetPolicyVersion)
        == 0
    )
    monkeypatch.setattr(session, "commit", original)
    user = await session.get(User, principal.user_id)
    previous = user.display_name
    user.display_name = "An unrelated change"
    with pytest.raises(policies.BudgetPolicyConflict, match="unrelated"):
        await policies.save(session, principal, body())
    assert (await session.get(User, principal.user_id)).display_name == previous


@pytest.mark.parametrize(
    "change",
    [
        {"max_tokens": True},
        {"max_tokens": -1},
        {"max_cost_usd_nanos": -1},
        {"expected_revision": True},
        {"client_operation_id": " "},
        {"owner_user_id": "someone_else"},
        {"grants_execution": True},
    ],
)
def test_owner_budget_input_is_bounded_and_cannot_assign_authority(change):
    with pytest.raises(ValidationError):
        policies.BudgetCommand(**{**body().model_dump(), **change})


async def test_owner_api_is_private_and_operator_status_cannot_bypass_org_permission(session):
    principal, org_id, _ = await organisation(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def sessions():
        async with maker() as other:
            yield other

    app = create_app()
    app.dependency_overrides[get_session] = sessions
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get("/v1/model-budget")).status_code == 401
        headers = auth_headers(principal.auth_subject)
        initial = await api.get("/v1/model-budget", headers=headers)
        assert initial.status_code == 200 and initial.json()["revision"] == 0
        assert initial.headers["Cache-Control"] == "no-store, private"
        command = body().model_dump()
        response = await api.put("/v1/model-budget", headers=headers, json=command)
        assert response.status_code == 200 and response.json()["current"]["revision"] == 1
        assert response.json()["saved_policy"]["actor_user_id"] == principal.user_id
        assert (
            await api.put(
                "/v1/model-budget", headers=headers, json={**command, "actor_user_id": "forged"}
            )
        ).status_code == 422
        org_path = f"/v1/organisations/{org_id}/model-budget"
        assert (await api.get(org_path, headers=headers)).status_code == 404
        assert (await api.put(org_path, headers=headers, json=command)).status_code == 404
        other = await api.get("/v1/model-budget", headers=auth_headers("other_budget_owner"))
        assert other.status_code == 200 and other.json()["policy"] is None
        assert principal.user_id not in other.text
        page = await api.get("/v1/model-budget/versions?limit=1", headers=headers)
        assert page.status_code == 200 and page.json()["versions"][0]["revision"] == 1
