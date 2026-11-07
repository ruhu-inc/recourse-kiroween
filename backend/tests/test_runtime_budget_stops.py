"""Exhaustion stops real runtime work; temporary UTC boundaries remain bounded retries."""

import json
from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.llm.base import ModelBudgetBusy, ModelPrivacyUnavailable
from app.llm.mock_provider import MockProvider
from app.models.durable import ApplicationStepCommit, AuthorityDecision, DurableTask, ModelCall
from app.models.identity import User
from app.models.network import AgentMandate, AgentMessage, HumanReview
from app.services import inbox, task_service
from app.workers import processor
from app.workers.service import process_job_request
from tests.conftest import auth_headers, requires_pg
from tests.test_api_network import client as client
from tests.test_model_allowance import _reserve, _work
from tests.test_model_budget import _work as branch_work
from tests.test_task_tree import _request, _tree
from tests.test_worker_failure_ledger import expire_claim, private_claim

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


class NoGeneration(MockProvider):
    async def complete(self, *args, **kwargs):
        raise AssertionError("exhausted or held capacity must not generate")


class NoCounting(NoGeneration):
    async def plan_completion(self, *args, **kwargs):
        raise AssertionError("known exhausted capacity must stop before counting")


async def test_professional_waits_for_reserved_capacity_without_queue_retry_or_new_usage(
    session,
    monkeypatch,
):
    monkeypatch.setenv("MODEL_PLATFORM_DAILY_MAX_TOKENS", "30")
    get_settings.cache_clear()
    _, _, held, holding_claim = await _work(session)
    holding_id = held.id
    reservation = await _reserve(session, holding_id, holding_claim)
    _, _, blocked, claim = await _work(session)
    blocked_id = blocked.id
    outcome = await processor.process(session, NoCounting(), claim)
    task = await session.get(DurableTask, blocked_id, populate_existing=True)
    assert outcome["outcome"] == "failed" and task.state == "waiting_for_user"
    assert "reserved" in task.stop_reason
    assert await count(session, ModelCall) == 1 and await count(session, HumanReview) == 0
    assert await count(session, AgentMessage) == 2
    receipt = await session.get(ModelCall, reservation.id)
    assert receipt.state == "reserved" and receipt.reserved_tokens == 30
    holding = await session.get(DurableTask, holding_id, populate_existing=True)
    assert holding.tokens_reserved == 30 and holding.tokens_used == 0
    decision = await session.scalar(select(AuthorityDecision))
    assert decision.decision == "deny" and decision.action_type == "worker_failure_record"
    first = await process_job_request(session, NoCounting(), get_settings(), claim.job_id)
    second = await process_job_request(session, NoCounting(), get_settings(), claim.job_id)
    assert (
        json.loads(first.body)["result"] == json.loads(second.body)["result"] == "already_completed"
    )
    assert await count(session, ApplicationStepCommit) == 1


@pytest.mark.parametrize("private", [False, True])
async def test_utc_admission_boundary_is_a_bounded_retry_not_a_permanent_resource_stop(
    session,
    private,
):
    if private:
        task_id, claim = await private_claim(session)
    else:
        _, _, task, claim = await _work(session)
        task_id = task.id
    await expire_claim(session, task_id, claim.job_id)

    class BoundaryProvider(NoGeneration):
        async def plan_completion(self, *args, **kwargs):
            raise ModelBudgetBusy("UTC admission day changed; retry is needed", retryable=True)

    response = await process_job_request(session, BoundaryProvider(), get_settings(), claim.job_id)
    assert response.status_code == 503 and json.loads(response.body)["result"] == "retry"
    assert (await session.get(DurableTask, task_id, populate_existing=True)).state == "queued"
    assert await count(session, ModelCall) == await count(session, ApplicationStepCommit) == 0


@pytest.mark.parametrize("private", [False, True])
async def test_unsafe_model_runtime_stops_without_counting_generating_or_queue_retry(
    session, private,
):
    if private:
        task_id, claim = await private_claim(session)
    else:
        _, _, task, claim = await _work(session)
        task_id = task.id
    await expire_claim(session, task_id, claim.job_id)

    class PrivateRuntime(NoGeneration):
        async def plan_completion(self, *args, **kwargs):
            raise ModelPrivacyUnavailable(
                "Private model callbacks or shared caching are not permitted",
            )

    response = await process_job_request(session, PrivateRuntime(), get_settings(), claim.job_id)
    assert response.status_code == 200 and json.loads(response.body)["outcome"] == "failed"
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.state == ("failed" if private else "waiting_for_user")
    assert "Private model callbacks" in task.stop_reason
    assert await count(session, ModelCall) == 0 and await count(session, HumanReview) == 0
    assert await count(session, ApplicationStepCommit) == 1
    again = await process_job_request(session, PrivateRuntime(), get_settings(), claim.job_id)
    assert json.loads(again.body)["result"] == "already_completed"


@pytest.mark.parametrize("tokens", [0, 1])
@pytest.mark.parametrize("ancestor", [False, True])
async def test_impossible_task_tokens_stop_before_counting_and_fence_the_affected_branch(
    session,
    tokens,
    ancestor,
):
    root, child, claim = await branch_work(session)
    root_id, child_id = root.id, child.id
    target = root if ancestor else child
    target.max_tokens = tokens
    await session.commit()
    with pytest.raises(processor.StaleJobLeaseError, match="token budget"):
        await processor.process(session, NoCounting(), claim)
    root = await session.get(DurableTask, root_id, populate_existing=True)
    child = await session.get(DurableTask, child_id, populate_existing=True)
    assert child.state == "expired" and "token budget" in child.stop_reason
    assert root.state == ("expired" if ancestor else "queued")
    assert await count(session, ModelCall) == await count(session, HumanReview) == 0


async def test_zero_task_cost_stops_before_generation_without_discarding_prior_usage(session):
    root, child, claim = await branch_work(session)
    task_id = child.id
    child.max_cost_usd_nanos = 0
    await session.commit()

    class PricedProvider(NoGeneration):
        async def plan_completion(self, *args, **kwargs):
            plan = await super().plan_completion(*args, **kwargs)
            return replace(plan, input_rate_usd_nanos=100, output_rate_usd_nanos=200)

    with pytest.raises(processor.StaleJobLeaseError, match="cost budget"):
        await processor.process(session, PricedProvider(), claim)
    child = await session.get(DurableTask, task_id, populate_existing=True)
    assert child.state == "expired" and child.cost_accounted_usd_nanos == 0
    assert await count(session, ModelCall) == 0


@pytest.mark.usefixtures("client")
async def test_http_hop_exhaustion_stops_parent_without_creating_a_child(request):
    http = request.getfixturevalue("client")
    headers = auth_headers("hop-owner")
    agent = (await http.get("/v1/my-agent", headers=headers)).json()["agent_id"]
    parent = (
        await http.post(
            "/v1/agent-tasks",
            headers=headers,
            json={"agent_id": agent, "goal": "Bounded work", "max_hop_depth": 0},
        )
    ).json()
    denied = await http.post(
        "/v1/agent-tasks",
        headers=headers,
        json={"agent_id": agent, "goal": "Beyond depth", "parent_task_id": parent["id"]},
    )
    assert denied.status_code == 409 and denied.json()["code"] == "task_limit"
    stopped = (await http.get("/v1/agent-tasks/" + parent["id"], headers=headers)).json()
    assert stopped["state"] == "expired" and "depth budget" in stopped["stop_reason"]
    listed = (await http.get("/v1/agent-tasks", headers=headers)).json()["tasks"]
    assert len(listed) == 1 and listed[0]["messages_used"] == 0


@pytest.mark.usefixtures("client")
async def test_invalid_child_allowance_does_not_stop_a_parent_with_remaining_depth(request):
    http = request.getfixturevalue("client")
    headers = auth_headers("depth-owner")
    agent = (await http.get("/v1/my-agent", headers=headers)).json()["agent_id"]
    parent = (
        await http.post(
            "/v1/agent-tasks",
            headers=headers,
            json={"agent_id": agent, "goal": "Bounded work", "max_hop_depth": 1},
        )
    ).json()
    denied = await http.post(
        "/v1/agent-tasks",
        headers=headers,
        json={
            "agent_id": agent,
            "goal": "Too much",
            "parent_task_id": parent["id"],
            "max_hop_depth": 1,
        },
    )
    assert denied.status_code == 409 and denied.json()["code"] == "task_state"
    current = (await http.get("/v1/agent-tasks/" + parent["id"], headers=headers)).json()
    assert current["state"] == "queued" and current["stop_reason"] is None


@pytest.mark.usefixtures("client")
async def test_repeated_recipient_creation_stops_only_the_affected_parent(session, request):
    http = request.getfixturevalue("client")
    personal, professional, _, root, child, _ = await _tree(session)
    root_id, child_id = root.id, child.id
    owner = await session.get(User, personal.owner_user_id)
    response = await http.post(
        "/v1/agent-tasks",
        headers=auth_headers(owner.auth_subject),
        json={
            "agent_id": personal.id,
            "matter_id": root.matter_id,
            "parent_task_id": child_id,
            "recipient_agent_id": professional.id,
            "goal": "Repeat counterparty",
            "max_messages": 2,
        },
    )
    assert response.status_code == 409 and response.json()["code"] == "task_limit"
    assert (await session.get(DurableTask, child_id, populate_existing=True)).state == "expired"
    assert (await session.get(DurableTask, root_id, populate_existing=True)).state == "queued"
    assert await count(session, DurableTask) == 2 and await count(session, AgentMessage) == 0


async def test_repeated_recipient_send_stops_leaf_without_consuming_ancestor_capacity(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    leaf = await task_service.create(
        session,
        owner_user_id=personal.owner_user_id,
        agent_id=personal.id,
        matter_id=root.matter_id,
        parent_task_id=child.id,
        goal="Bounded leaf",
        max_messages=2,
    )
    await session.commit()
    leaf_id, root_id, child_id, mandate_id = leaf.id, root.id, child.id, mandate.id
    request = _request(personal, professional, mandate, thread, cid="cycle", task_id=leaf_id)
    with pytest.raises(task_service.TaskLimitError, match="repeat"):
        await inbox.send_message(session, **request)
    assert (await session.get(DurableTask, leaf_id)).state == "expired"
    for identity in (root_id, child_id):
        task = await session.get(DurableTask, identity)
        assert task.state == "queued" and task.messages_used == 0
    assert (await session.get(AgentMandate, mandate_id)).messages_used == 0
    assert await count(session, AgentMessage) == 0


async def test_narrowed_message_permission_is_rechecked_before_reserving_capacity(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    mandate.max_messages = 1
    request = _request(personal, professional, mandate, thread, cid="narrowed", task_id=child.id)
    root_id, mandate_id = root.id, mandate.id
    await session.commit()
    with pytest.raises(task_service.TaskStateError, match="confirmed permission"):
        await inbox.send_message(session, **request)
    assert (await session.get(DurableTask, root_id)).messages_used == 0
    assert (await session.get(AgentMandate, mandate_id)).messages_used == 0
    assert await count(session, AgentMessage) == 0
