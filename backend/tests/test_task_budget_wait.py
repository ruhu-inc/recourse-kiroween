"""Resource waits stop actual work and require an authenticated, bounded resume."""

import asyncio
import json
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.db.session import get_session
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.durable import DurableTask, ModelCall, OutboxEvent, ProcessingJob
from app.models.identity import AgentIdentity
from app.models.message_budget import MessageAllowance, TaskBudgetResume, TaskBudgetWait
from app.models.network import AgentInboxReceipt, AgentMandate, AgentMessage
from app.services import inbox, task_budget_wait, task_service
from app.services import message_budget as budgets
from app.services.durable_step import StaleLeaseError, StepRequest, commit_step, hash_payload
from app.services.lease import LeaseUnavailableError, acquire_lease
from app.workers import processor
from tests.conftest import auth_headers, requires_pg
from tests.test_message_budget import actor, body, count, send, setup
from tests.test_task_controls import _linked_task
from tests.test_task_tree import _request, _tree

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def exhaust(session, work):
    principal = await actor(session, work.owner)
    await budgets.save(session, principal, body(0))
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await send(session, work)
    return principal


async def test_wait_is_durable_fenced_and_needs_explicit_resume_without_new_grants(session):
    work = await setup(session)
    original = await session.get(DurableTask, work.task)
    revision, fence = original.state_revision, original.lease_fencing_token
    principal = await exhaust(session, work)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as fresh:
        task = await fresh.get(DurableTask, work.task)
        wait = await fresh.get(TaskBudgetWait, task.budget_wait_id)
        snapshot = json.loads(wait.snapshot)
        assert task.state == "waiting_for_user" and task.paused_from_state == "queued"
        assert task.state_revision == revision + 1 and task.lease_fencing_token == fence + 1
        assert snapshot["decision"] == "deny" and snapshot["grants_execution"] is False
        assert hash_payload(snapshot) == wait.snapshot_hash
        assert all("binding" not in entry and len(entry["binding_hash"]) == 64
                   for entry in snapshot["tasks"])
        assert "UTC" in task.stop_reason and task.lease_expires_at is None
        with pytest.raises(LeaseUnavailableError, match="waiting for budget"):
            await acquire_lease(fresh, work.task)
        with pytest.raises(task_service.TaskStateError, match="explicit owner resume"):
            await send(fresh, work, operation="blocked")
        with pytest.raises(budgets.MessageBudgetUnavailable):
            await task_service.resume(fresh, task_id=work.task, owner_user_id=work.owner)
    await budgets.save(session, principal, body(1, revision=1, operation="raise"))
    assert (await session.get(DurableTask, work.task, populate_existing=True)).budget_wait_id
    resumed = await task_service.resume(session, task_id=work.task, owner_user_id=work.owner)
    assert resumed.state == "queued" and resumed.budget_wait_id is None
    assert resumed.max_messages == 6 and resumed.messages_used == 0
    assert (await session.get(AgentMandate, work.mandate)).messages_used == 0
    assert await count(session, TaskBudgetWait) == await count(session, TaskBudgetResume) == 1
    assert await count(session, AgentMessage) == await count(session, ModelCall) == 0
    receipt = await session.scalar(select(TaskBudgetResume))
    restored = json.loads(receipt.snapshot)
    assert restored["actor_user_id"] == work.owner and restored["grants_execution"] is False
    assert hash_payload(restored) == receipt.snapshot_hash
    assert (await send(session, work)).id


async def test_wait_fences_jobs_holds_late_replies_and_preserves_uncertain_dispatch(session):
    personal, _, professional, mandate, task, thread, origin, job = await _linked_task(session)
    task_id, owner, agent_id, prof_id = (
        task.id,
        personal.owner_user_id,
        personal.id,
        professional.id,
    )
    thread_id, origin_id, mandate_id, question, job_id = (
        thread.id,
        origin.id,
        mandate.id,
        mandate.question,
        job.id,
    )
    claim = await processor.claim_job(session, job_id)
    await session.refresh(task)
    old_fence, old_revision = task.lease_fencing_token, task.state_revision
    events = [
        OutboxEvent(
            task_id=task_id,
            type="peer_message",
            payload="{}",
            payload_hash="h",
            idempotency_key="budget_" + state,
            status=state,
        )
        for state in ("pending", "dispatching")
    ]
    session.add_all(events)
    await session.commit()
    principal = await actor(session, owner)
    await budgets.save(session, principal, body(1))
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await inbox.send_message(
            session,
            authenticated_agent_id=agent_id,
            msg=inbox.OutboundMessage(
                thread_id,
                "second",
                prof_id,
                "service_query",
                "Contact",
                question,
                task_id=task_id,
                mandate_id=mandate_id,
            ),
        )
    task = await session.get(DurableTask, task_id)
    await session.refresh(job)
    assert job.state == "paused" and job.lease_token > claim.lease_token
    assert await processor.claim_job(session, job_id) is None
    with pytest.raises(StaleLeaseError):
        await commit_step(
            session,
            StepRequest(
                task_id=task_id,
                step_id="stale-budget-worker",
                fencing_token=old_fence,
                expected_state_revision=old_revision,
                input_hash="before-wait",
                next_state="running",
            ),
        )
    late = await inbox.send_message(
        session,
        authenticated_agent_id=prof_id,
        msg=inbox.OutboundMessage(
            thread_id,
            "late",
            agent_id,
            "result",
            "Professional reply",
            '{"text":"Service information"}',
            in_reply_to=origin_id,
        ),
    )
    late_id = late.id
    receipt = await session.scalar(
        select(AgentInboxReceipt).where(AgentInboxReceipt.message_id == late_id)
    )
    assert receipt.status == "held_for_resume"
    assert await processor.enqueue_for_message(session, late, "j") is None
    await budgets.save(session, principal, body(2, revision=1, operation="raise"))
    await task_service.resume(session, task_id=task_id, owner_user_id=owner)
    await session.refresh(job)
    await session.refresh(receipt)
    assert job.state == "queued" and receipt.status == "received"
    events = list((await session.execute(select(OutboxEvent).order_by(OutboxEvent.id))).scalars())
    assert {event.status for event in events} == {"pending", "reconciliation_required"}


async def test_revoked_permission_cannot_resume_but_cancellation_preserves_stop_evidence(session):
    work = await setup(session)
    principal = await exhaust(session, work)
    await budgets.save(session, principal, body(1, revision=1, operation="raise"))
    mandate = await session.get(AgentMandate, work.mandate)
    mandate.state = "revoked"
    await session.commit()
    with pytest.raises(task_service.TaskStateError, match="renewed disclosure"):
        await task_service.resume(session, task_id=work.task, owner_user_id=work.owner)
    cancelled = await task_service.cancel(session, task_id=work.task, owner_user_id=work.owner)
    assert cancelled.state == "cancelled" and cancelled.budget_wait_id is None
    assert await count(session, TaskBudgetWait) == 1 and await count(session, TaskBudgetResume) == 0
    assert await count(session, AgentMessage) == 0


@pytest.mark.parametrize("damage", ["receipt", "grant", "fence"])
async def test_changed_wait_or_task_cannot_authorise_resume(session, damage):
    work = await setup(session)
    principal = await exhaust(session, work)
    await budgets.save(session, principal, body(1, revision=1, operation="raise"))
    task = await session.get(DurableTask, work.task)
    if damage == "receipt":
        receipt = await session.get(TaskBudgetWait, task.budget_wait_id)
        receipt.snapshot = "{}"
    elif damage == "grant":
        task.max_messages += 1
    else:
        task.lease_fencing_token += 1
    await session.commit()
    with pytest.raises(task_service.TaskStateError, match="investigation"):
        await task_service.resume(session, task_id=work.task, owner_user_id=work.owner)
    assert await count(session, TaskBudgetResume) == 0
    assert (await session.get(DurableTask, work.task)).budget_wait_id


@pytest.mark.parametrize("change", ["revision", "sender", "limit"])
async def test_failure_does_not_stop_newer_work_or_ignore_new_capacity(
    session, monkeypatch, change
):
    work = await setup(session)
    principal = await actor(session, work.owner)
    await budgets.save(session, principal, body(0))
    original = budgets.latch_failure
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def changed(connection, error):
        await connection.rollback()
        async with maker() as other:
            if change == "revision":
                await other.execute(
                    text(
                        "UPDATE durable_tasks SET state_revision=state_revision+1 " "WHERE id=:id"
                    ),
                    {"id": work.task},
                )
                await other.commit()
            elif change == "sender":
                sender = await other.get(AgentIdentity, work.sender)
                sender.status = "inactive"
                await other.commit()
            else:
                await budgets.save(other, principal, body(1, revision=1, operation="raise"))
        await original(connection, error)

    monkeypatch.setattr(budgets, "latch_failure", changed)
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await send(session, work)
    task = await session.get(DurableTask, work.task)
    assert task.state == "queued" and task.budget_wait_id is None
    assert await count(session, TaskBudgetWait) == await count(session, AgentMessage) == 0
    if change == "limit":
        assert (await send(session, work)).id


async def test_stop_failure_rolls_back_task_and_keeps_restrictive_quota(session, monkeypatch):
    work = await setup(session)
    monkeypatch.setenv("MESSAGE_USER_DAILY_MAX_MESSAGES", "0")
    get_settings.cache_clear()

    async def crash(*args, **kwargs):
        raise RuntimeError("synthetic stop failure")

    monkeypatch.setattr(task_service, "_stop_effects", crash)
    with pytest.raises(RuntimeError, match="stop failure"):
        await send(session, work)
    task = await session.get(DurableTask, work.task)
    assert task.state == "queued" and task.budget_wait_id is None
    assert await count(session, TaskBudgetWait) == await count(session, AgentMessage) == 0
    rows = list((await session.execute(select(MessageAllowance))).scalars())
    assert min(row.max_messages for row in rows) == 0


async def test_failed_database_stop_guard_cannot_create_wait_evidence(session, monkeypatch):
    work = await setup(session)
    principal = await actor(session, work.owner)
    await budgets.save(session, principal, body(0))
    original = task_budget_wait.stop_guard

    async def changed(connection, task, reason, **kwargs):
        await connection.execute(
            text("UPDATE durable_tasks SET state_revision=state_revision+1 " "WHERE id=:id"),
            {"id": task.id},
        )
        return await original(connection, task, reason, **kwargs)

    monkeypatch.setattr(task_budget_wait, "stop_guard", changed)
    with pytest.raises(task_service.TaskStateError, match="changed before the budget stop"):
        await send(session, work)
    task = await session.get(DurableTask, work.task)
    assert task.state == "queued" and task.state_revision == 0 and task.budget_wait_id is None
    assert await count(session, TaskBudgetWait) == await count(session, AgentMessage) == 0
    assert (await session.get(AgentMandate, work.mandate)).messages_used == 0


async def test_http_wait_and_resume_are_private_owner_scoped_and_capacity_checked(session):
    work = await setup(session)
    principal = await exhaust(session, work)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def sessions():
        async with maker() as other:
            yield other

    app = create_app()
    app.dependency_overrides[get_session] = sessions
    path = "/v1/agent-tasks/" + work.task
    headers = auth_headers(principal.auth_subject)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        listing = await api.get(
            "/v1/agent-tasks", headers=headers, params={"mandate_id": work.mandate, "limit": 1}
        )
        assert listing.json()["tasks"][0]["id"] == work.task
        assert listing.json()["next_after_id"] == work.task
        empty = await api.get(
            "/v1/agent-tasks",
            headers=auth_headers("another-owner"),
            params={"mandate_id": work.mandate},
        )
        assert empty.status_code == 200 and empty.json()["tasks"] == []
        response = await api.get(path, headers=headers)
        assert response.json()["budget_wait_id"] and response.json()["state"] == "waiting_for_user"
        assert response.headers["Cache-Control"] == "no-store, private"
        assert (
            await api.post(path + "/resume", headers=auth_headers("another-owner"))
        ).status_code == 404
        denied = await api.post(path + "/resume", headers=headers)
        assert denied.status_code == 429 and denied.json()["code"] == "message_budget"
        await budgets.save(session, principal, body(1, revision=1, operation="raise"))
        resumed = await api.post(path + "/resume", headers=headers)
        assert resumed.status_code == 200 and resumed.json()["budget_wait_id"] is None


async def test_budget_wait_cascades_without_replacing_an_independent_owner_pause(session):
    personal, professional, mandate, root, child, thread = await _tree(session)
    root_id, child_id, owner = root.id, child.id, personal.owner_user_id
    sibling = await task_service.create(
        session,
        owner_user_id=owner,
        agent_id=personal.id,
        matter_id=root.matter_id,
        parent_task_id=root_id,
        goal="Another branch",
        max_messages=2,
    )
    sibling_id = sibling.id
    await session.commit()
    request = _request(personal, professional, mandate, thread, cid="blocked", task_id=root_id)
    await task_service.pause(session, task_id=child_id, owner_user_id=owner)
    principal = await actor(session, owner)
    await budgets.save(session, principal, body(0))
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await inbox.send_message(session, **request)
    root = await session.get(DurableTask, root_id)
    sibling = await session.get(DurableTask, sibling_id)
    child = await session.get(DurableTask, child_id)
    assert root.budget_wait_id == sibling.budget_wait_id and root.budget_wait_id
    assert child.state == "paused" and child.budget_wait_id is None
    with pytest.raises(task_service.TaskStateError, match="waiting for budget"):
        await task_service.resume(session, task_id=sibling_id, owner_user_id=owner)
    await budgets.save(session, principal, body(1, revision=1, operation="raise"))
    await task_service.resume(session, task_id=root_id, owner_user_id=owner)
    assert (await session.get(DurableTask, sibling_id)).state == "queued"
    assert (await session.get(DurableTask, child_id)).state == "paused"


@pytest.mark.parametrize("change", ["owner", "expiry", "day"])
async def test_final_resume_guard_rejects_changed_authority_or_time(session, monkeypatch, change):
    work = await setup(session)
    principal = await exhaust(session, work)
    await budgets.save(session, principal, body(1, revision=1, operation="raise"))
    original = task_budget_wait.resume_capacity

    async def changed(connection, task):
        scopes = await original(connection, task)
        if change == "owner":
            # Null is rejected by the column, so use the real professional owner.
            professional = await connection.get(AgentIdentity, work.recipient)
            await connection.execute(
                text("UPDATE durable_tasks SET owner_user_id=:owner " "WHERE id=:id"),
                {"owner": professional.owner_user_id, "id": work.task},
            )
        elif change == "expiry":
            await connection.execute(
                text(
                    "UPDATE durable_tasks SET expires_at=clock_timestamp() "
                    "- interval '1 second' WHERE id=:id"
                ),
                {"id": work.task},
            )
        else:
            previous = await task_service.database_time(connection) - timedelta(days=1)
            scopes[0]["period_start"] = previous.date().isoformat()
        return scopes

    monkeypatch.setattr(task_budget_wait, "resume_capacity", changed)
    with pytest.raises(task_service.TaskStateError, match="changed before budget resume"):
        await task_service.resume(session, task_id=work.task, owner_user_id=work.owner)
    assert await count(session, TaskBudgetResume) == await count(session, AgentMessage) == 0
    task = await session.get(DurableTask, work.task)
    assert task.state == "waiting_for_user" and task.owner_user_id == work.owner


async def test_model_finishing_after_budget_wait_keeps_usage_without_releasing_output(session):
    personal, _, professional, mandate, task, thread, origin, job = await _linked_task(session)
    owner, task_id, job_id = personal.owner_user_id, task.id, job.id
    next_message = dict(
        authenticated_agent_id=personal.id,
        msg=inbox.OutboundMessage(
            thread.id,
            "exhaust",
            professional.id,
            "service_query",
            "Contact",
            mandate.question,
            task_id=task_id,
            mandate_id=mandate.id,
        ),
    )
    claim = await processor.claim_job(session, job_id)
    principal = await actor(session, owner)
    await budgets.save(session, principal, body(1))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class WaitingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "A generated service answer.")

    async def process():
        async with maker() as other:
            return await processor.process(other, WaitingProvider(), claim)

    running = asyncio.create_task(process())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        async with maker() as other:
            with pytest.raises(budgets.MessageBudgetUnavailable):
                await inbox.send_message(other, **next_message)
    finally:
        finish.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await asyncio.wait_for(running, timeout=5)
    async with maker() as other:
        assert (await other.get(ProcessingJob, job_id)).state == "paused"
        assert (await other.get(DurableTask, task_id)).budget_wait_id
        paid = await other.scalar(select(ModelCall))
        assert paid.state == "settled" and paid.accounted_tokens > 0
        messages = list((await other.execute(select(AgentMessage))).scalars())
        assert len(messages) == 1 and messages[0].id == origin.id
