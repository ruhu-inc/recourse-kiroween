"""Sender quotas use real appends; fixtures do not establish live/legal authority."""

import asyncio
import json
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.auth import Principal
from app.core.config import get_settings
from app.db.session import get_session
from app.main import create_app
from app.models.durable import DurableTask, ModelCall
from app.models.identity import AgentIdentity, User
from app.models.message_budget import (
    MessageAdmission,
    MessageAdmissionScope,
    MessageAllowance,
    MessageBudgetPolicy,
    MessageBudgetVersion,
    MessageSenderGuard,
)
from app.models.network import AgentMandate, AgentMessage, HumanReview, ThreadControlOperation
from app.services import budget_policy, inbox, review_service, task_service
from app.services import message_budget as budgets
from app.services.authority import PERM_MANAGE_BUDGET
from app.services.durable_step import hash_payload
from tests.conftest import SCOPE, auth_headers, grant_test_mandate, requires_pg
from tests.test_inbox import _agent, _q, _thread
from tests.test_owner_model_budget import organisation
from tests.test_thread_control import command, pending

pytestmark = requires_pg


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@dataclass(frozen=True)
class Work:
    sender: str
    recipient: str
    owner: str
    task: str
    mandate: str
    thread: str
    message: inbox.OutboundMessage


async def setup(session, client=None, recipient=None):
    client = client or await _agent(session)
    recipient = recipient or await _agent(session, "firm")
    _, mandate = await grant_test_mandate(session, personal_agent=client, recipients=[recipient])
    root = await task_service.coordination_task(session, mandate)
    await session.commit()
    thread = await _thread(session, client, recipient)
    return Work(
        client.id,
        recipient.id,
        client.owner_user_id,
        root.id,
        mandate.id,
        thread.id,
        _q(thread, recipient, mandate=mandate),
    )


async def actor(session, owner):
    user = await session.get(User, owner)
    return Principal(user.id, user.auth_subject)


def body(maximum, *, revision=0, operation="limit"):
    return budgets.MessageBudgetCommand(
        client_operation_id=operation, expected_revision=revision, max_messages=maximum
    )


async def send(session, work, *, operation=None):
    msg = replace(work.message, client_message_id=operation) if operation else work.message
    return await inbox.send_message(session, authenticated_agent_id=work.sender, msg=msg)


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def test_policy_views_are_read_only_and_do_not_invent_owner_approval(session):
    client = await _agent(session)
    principal = await actor(session, client.owner_user_id)
    view = await budgets.inspect(session, principal)
    assert view["revision"] == 0 and view["policy"] is None
    assert view["accounting_state"] == "not_started" and view["grants_execution"] is False
    assert await count(session, MessageBudgetPolicy) == await count(session, MessageAllowance) == 0


async def test_message_and_scope_receipts_commit_atomically_and_replay_is_free(session):
    work = await setup(session)
    principal = await actor(session, work.owner)
    policy = await budgets.save(session, principal, body(1))
    first = await send(session, work)
    message_id = first.id
    evidence = await session.get(MessageAdmission, message_id)
    snapshot = json.loads(evidence.snapshot)
    assert (
        hash_payload(snapshot) == evidence.snapshot_hash and snapshot["grants_execution"] is False
    )
    assert snapshot["payload_hash"] == first.payload_hash and "question" not in evidence.snapshot
    assert {row["policy_version_id"] for row in snapshot["scopes"]} == {None, policy["id"]}
    assert (await send(session, work)).id == message_id
    assert await count(session, MessageAdmission) == 1
    assert await count(session, MessageAdmissionScope) == 2
    assert (await session.get(AgentMandate, work.mandate)).messages_used == 1
    view = await budgets.inspect(session, principal)
    assert view["today"]["messages_admitted"] == 1 and view["today"]["messages_available"] == 0


async def test_daily_limit_rolls_back_task_and_mandate_charge(session):
    work = await setup(session)
    principal = await actor(session, work.owner)
    await budgets.save(session, principal, body(0))
    with pytest.raises(budgets.MessageBudgetUnavailable, match="UTC"):
        await send(session, work)
    assert await count(session, AgentMessage) == await count(session, MessageAdmission) == 0
    assert (await session.get(DurableTask, work.task)).messages_used == 0
    assert (await session.get(AgentMandate, work.mandate)).messages_used == 0


async def test_owner_raise_restores_capacity_without_resetting_existing_grants(session):
    work = await setup(session)
    principal = await actor(session, work.owner)
    original = body(1)
    first_policy = await budgets.save(session, principal, original)
    await send(session, work)
    await budgets.save(session, principal, body(2, revision=1, operation="raise"))
    assert (await budgets.save(session, principal, original))["id"] == first_policy["id"]
    await send(session, work, operation="second")
    view = await budgets.inspect(session, principal)
    assert view["revision"] == 2 and view["today"]["messages_admitted"] == 2
    page = await budgets.history(session, principal, limit=1)
    rest = await budgets.history(session, principal, after_revision=page[0]["revision"])
    assert [row["revision"] for row in [*page, *rest]] == [1, 2]
    assert (await session.get(DurableTask, work.task)).max_messages == 6
    with pytest.raises(budgets.MessagePolicyConflict):
        await budgets.save(session, principal, body(3))


async def test_last_platform_slot_is_atomic_across_different_tasks(session, monkeypatch):
    monkeypatch.setenv("MESSAGE_PLATFORM_DAILY_MAX_MESSAGES", "1")
    get_settings.cache_clear()
    first, second = await setup(session), await setup(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def attempt(work):
        async with maker() as other:
            try:
                return (await send(other, work)).id
            except budgets.MessageBudgetUnavailable as exc:
                return exc

    results = await asyncio.wait_for(asyncio.gather(attempt(first), attempt(second)), timeout=15)
    assert sum(isinstance(row, str) for row in results) == 1
    assert sum(isinstance(row, budgets.MessageBudgetUnavailable) for row in results) == 1
    assert await count(session, AgentMessage) == 1
    tasks = [await session.get(DurableTask, work.task) for work in (first, second)]
    assert sorted(row.messages_used for row in tasks) == [0, 1]


async def test_same_sender_shares_limit_across_different_matters(session):
    client = await _agent(session)
    first, second = await setup(session, client), await setup(session, client)
    principal = await actor(session, first.owner)
    await budgets.save(session, principal, body(1))
    await send(session, first)
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await send(session, second)
    assert await count(session, AgentMessage) == 1


async def test_professional_exact_reply_race_is_idempotent_with_one_remaining_slot(session):
    work = await setup(session)
    await send(session, work)
    owner = (await session.get(AgentIdentity, work.recipient)).owner_user_id
    principal = await actor(session, owner)
    await budgets.save(session, principal, body(1))
    reply = inbox.OutboundMessage(
        work.thread, "reply", work.sender, "result", "service facts", "{}"
    )
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def append():
        async with maker() as other:
            return (
                await inbox.send_message(other, authenticated_agent_id=work.recipient, msg=reply)
            ).id

    result = await asyncio.wait_for(asyncio.gather(append(), append()), timeout=15)
    assert result[0] == result[1]
    view = await budgets.inspect(session, principal)
    assert view["today"]["messages_admitted"] == 1


async def test_cancellation_is_minimal_and_available_after_quota_and_mandate_revocation(session):
    work = await setup(session)
    await send(session, work)
    principal = await actor(session, work.owner)
    await budgets.save(session, principal, body(0))
    mandate = await session.get(AgentMandate, work.mandate)
    mandate.state = "revoked"
    await session.commit()
    cancelled = await inbox.send_message(
        session,
        authenticated_agent_id=work.sender,
        msg=inbox.OutboundMessage(
            work.thread,
            "cancel",
            work.recipient,
            "cancel",
            "private information must not be sent",
            "private payload",
            task_id=work.task,
        ),
    )
    assert cancelled.purpose == "cancel" and cancelled.payload == "{}"
    receipt = await session.get(MessageAdmission, cancelled.id)
    assert json.loads(receipt.snapshot)["classification"] == "cancellation_control"
    assert await count(session, MessageAdmissionScope) == 2
    assert (await session.get(DurableTask, work.task)).state == "cancelled"


async def test_failed_record_rolls_back_message_quota_and_original_budget(session, monkeypatch):
    work = await setup(session)
    original = budgets.record

    async def crash(*args, **kwargs):
        await original(*args, **kwargs)
        await session.flush()
        raise RuntimeError("synthetic message receipt failure")

    monkeypatch.setattr(budgets, "record", crash)
    with pytest.raises(RuntimeError, match="receipt failure"):
        await send(session, work)
    for model in (
        AgentMessage,
        MessageAdmission,
        MessageAdmissionScope,
        MessageAllowance,
        MessageSenderGuard,
    ):
        assert await count(session, model) == 0
    assert (await session.get(AgentMandate, work.mandate)).messages_used == 0


async def test_guard_change_after_reads_cannot_commit_a_message(session, monkeypatch):
    work = await setup(session)
    original, called = budgets.guard, 0

    async def changed(connection, context, **kwargs):
        nonlocal called
        called += 1
        if called == 2:
            await connection.execute(
                text("UPDATE agent_identities SET revision=revision+1 WHERE id=:id"),
                {"id": work.sender},
            )
        return await original(connection, context, **kwargs)

    monkeypatch.setattr(budgets, "guard", changed)
    with pytest.raises(budgets.MessageBudgetUnavailable, match="sender"):
        await send(session, work)
    assert await count(session, AgentMessage) == 0
    assert (await session.get(AgentIdentity, work.sender)).revision == 1


async def test_restrictive_platform_limit_survives_rollback_and_stale_process(session, monkeypatch):
    work = await setup(session)
    monkeypatch.setenv("MESSAGE_USER_DAILY_MAX_MESSAGES", "0")
    get_settings.cache_clear()
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await send(session, work)
    monkeypatch.setenv("MESSAGE_USER_DAILY_MAX_MESSAGES", "200")
    get_settings.cache_clear()
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await task_service.resume(session, task_id=work.task, owner_user_id=work.owner)
    assert await count(session, AgentMessage) == 0
    principal = await actor(session, work.owner)
    assert (await budgets.inspect(session, principal))["today"]["max_messages"] == 0


@pytest.mark.parametrize("old_host_timestamp", [False, True])
async def test_new_ungated_message_blocks_further_delivery_without_guessing_ownership(
    session,
    old_host_timestamp,
):
    work = await setup(session)
    await send(session, work)
    unguarded = AgentMessage(
        thread_id=work.thread,
        sender_agent_id=work.sender,
        recipient_agent_id=work.recipient,
        client_message_id="ungated",
        task_id=work.task,
        message_type="service_query",
        purpose="fixture",
        payload="{}",
        payload_hash="fixture",
    )
    if old_host_timestamp:
        unguarded.created_at = await task_service.database_time(session) - timedelta(days=2)
    session.add(unguarded)
    await session.commit()
    with pytest.raises(task_service.TaskPermissionError, match="investigation"):
        await budgets.verify_receipt(session, unguarded)
    with pytest.raises(budgets.MessageBudgetUnavailable, match="unallocated"):
        await send(session, work, operation="second")
    principal = await actor(session, work.owner)
    view = await budgets.inspect(session, principal)
    assert view["accounting_state"] == "incomplete" and view["today"]["messages_available"] is None
    assert "ungated" not in str(view)


async def test_pre_enforcement_history_is_not_falsely_attributed_to_current_owner(session):
    work = await setup(session)
    session.add(
        AgentMessage(
            thread_id=work.thread,
            sender_agent_id=work.sender,
            recipient_agent_id=work.recipient,
            client_message_id="legacy",
            message_type="result",
            purpose="legacy fixture",
            payload="{}",
            payload_hash="legacy",
            created_at=await task_service.database_time(session) - timedelta(days=1),
        )
    )
    await session.commit()
    await send(session, work)
    principal = await actor(session, work.owner)
    view = await budgets.inspect(session, principal)
    assert view["today"]["messages_admitted"] == 1
    assert "not inferred" in view["coverage"] and await count(session, MessageAdmission) == 1


async def test_missing_new_admission_is_not_treated_as_legacy_on_exact_retry(session):
    work = await setup(session)
    message = await send(session, work)
    message_id = message.id
    await session.execute(
        text("DELETE FROM message_admission_scopes WHERE message_id=:id"), {"id": message_id}
    )
    await session.execute(
        text("DELETE FROM message_admissions WHERE message_id=:id"), {"id": message_id}
    )
    await session.commit()
    with pytest.raises(task_service.TaskPermissionError, match="investigation"):
        await send(session, work)
    assert await count(session, AgentMessage) == 1


async def test_org_permission_revocation_blocks_new_policy_and_exact_old_replay(session):
    principal, org_id, membership_id = await organisation(session, permissions=PERM_MANAGE_BUDGET)
    command = body(1)
    await budgets.save(session, principal, command, organisation_id=org_id)
    from app.models.identity import Membership

    membership = await session.get(Membership, membership_id)
    membership.status = "revoked"
    await session.commit()
    with pytest.raises(budget_policy.BudgetPolicyAccessError):
        await budgets.save(session, principal, command, organisation_id=org_id)
    with pytest.raises(budget_policy.BudgetPolicyAccessError):
        await budgets.history(session, principal, organisation_id=org_id)


async def test_organisation_limit_is_shared_across_professional_agents(session):
    principal, org_id, _ = await organisation(session, permissions=PERM_MANAGE_BUDGET)
    recipients = [
        AgentIdentity(agent_type="firm", owner_org_id=org_id, display_name=name)
        for name in ("One", "Two")
    ]
    session.add_all(recipients)
    await session.commit()
    first = await setup(session, recipient=recipients[0])
    second = await setup(session, recipient=recipients[1])
    await send(session, first)
    await send(session, second)
    await budgets.save(session, principal, body(1), organisation_id=org_id)
    await inbox.send_message(
        session,
        authenticated_agent_id=first.recipient,
        msg=inbox.OutboundMessage(first.thread, "reply", first.sender, "result", "fixture", "{}"),
    )
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await inbox.send_message(
            session,
            authenticated_agent_id=second.recipient,
            msg=inbox.OutboundMessage(
                second.thread, "reply", second.sender, "result", "fixture", "{}"
            ),
        )
    view = await budgets.inspect(session, principal, organisation_id=org_id)
    assert view["today"]["messages_admitted"] == 1


async def test_parallel_human_reviews_do_not_upgrade_shared_identity_locks(session):
    from app.llm.mock_provider import MockProvider
    from app.workers import processor
    from tests.conftest import published_professional
    from tests.test_model_allowance import _work

    _, professional, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"}
    )
    user_id = professional.owner_user_id
    reviews = []
    for _ in range(2):
        _, _, _, claim = await _work(session, professional=professional)
        result = await processor.process(session, MockProvider(), claim)
        review = await session.get(HumanReview, result["review_id"])
        reviews.append((review.id, review.draft_content))
    principal = await actor(session, user_id)
    await budgets.save(session, principal, body(1))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def decide(review_id, content):
        async with maker() as other:
            try:
                return await review_service.approve(
                    other, review_id=review_id, reviewer_user_id=user_id, reply_scope=SCOPE,
                    approved_content=content,
                )
            except budgets.MessageBudgetUnavailable as exc:
                return exc

    results = await asyncio.wait_for(asyncio.gather(*(decide(*row) for row in reviews)), timeout=15)
    assert sum(isinstance(row, budgets.MessageBudgetUnavailable) for row in results) == 1
    states = [
        (await session.get(HumanReview, row[0], populate_existing=True)).state for row in reviews
    ]
    assert sorted(states) == ["approved", "pending"]
    assert await count(session, ModelCall) == 2 and await count(session, AgentMessage) == 3


async def test_concurrent_exact_policy_commands_have_one_revision(session):
    client = await _agent(session)
    principal = await actor(session, client.owner_user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def save():
        async with maker() as other:
            return await budgets.save(other, principal, body(2))

    first, second = await asyncio.wait_for(asyncio.gather(save(), save()), timeout=15)
    assert first["id"] == second["id"]
    assert await count(session, MessageBudgetVersion) == 1


async def test_automatic_worker_stops_without_delivery_or_manual_cancel(
    session,
    enable_autonomous_release,
):
    from app.llm.mock_provider import MockProvider
    from app.workers import processor
    from tests.conftest import published_professional
    from tests.test_model_allowance import _work

    _, professional, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"}
    )
    _, _, root, claim = await _work(session, professional=professional)
    root_id = root.id
    principal = await actor(session, professional.owner_user_id)
    await budgets.save(session, principal, body(0))
    result = await processor.process(session, MockProvider(), claim)
    assert result["outcome"] == "failed" and "message allowance" in result["reason"]
    root = await session.get(DurableTask, root_id, populate_existing=True)
    assert root.state == "waiting_for_user" and not root.cancel_requested
    assert await count(session, AgentMessage) == 1 and await count(session, ModelCall) == 1


async def test_api_denied_send_is_not_accepted_but_minimal_cancel_still_succeeds(session):
    from app.models.inquiry import Inquiry

    work = await setup(session)
    root = await session.get(DurableTask, work.task)
    matter = await session.get(Inquiry, root.matter_id)
    matter.jurisdiction = "fixture"
    await session.commit()
    principal = await actor(session, work.owner)
    await budgets.save(session, principal, body(0))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def sessions():
        async with maker() as other:
            yield other

    app = create_app()
    app.dependency_overrides[get_session] = sessions
    headers = auth_headers(principal.auth_subject)
    path = "/v1/agent-network/messages?acting_agent_id=" + work.sender
    payload = {
        "thread_id": work.thread,
        "client_message_id": "blocked",
        "recipient_agent_id": work.recipient,
        "message_type": "service_query",
        "purpose": work.message.purpose,
        "payload": work.message.payload,
        "mandate_id": work.mandate,
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        response = await api.post(path, headers=headers, json=payload)
        assert response.status_code == 429 and response.json()["code"] == "message_budget"
        cancelled = await api.post(
            path,
            headers=headers,
            json={
                **payload,
                "client_message_id": "cancel",
                "message_type": "cancel",
                "task_id": work.task,
                "purpose": "private text",
                "payload": "private text",
            },
        )
        assert cancelled.status_code == 202
    messages = list((await session.execute(select(AgentMessage))).scalars())
    assert len(messages) == 1 and messages[0].purpose == "cancel" and messages[0].payload == "{}"


@pytest.mark.parametrize("damage", ["payload", "allocation", "receipt"])
async def test_replay_cannot_hide_a_damaged_message_receipt(session, damage):
    work = await setup(session)
    sent = await send(session, work)
    if damage == "payload":
        sent.payload = "changed without its content hash"
    elif damage == "allocation":
        link = await session.scalar(
            select(MessageAdmissionScope).where(MessageAdmissionScope.message_id == sent.id)
        )
        await session.delete(link)
    else:
        evidence = await session.get(MessageAdmission, sent.id)
        evidence.snapshot = "{}"
    await session.commit()
    with pytest.raises(task_service.TaskPermissionError, match="investigation"):
        await send(session, work)
    assert await count(session, AgentMessage) == 1


async def test_human_reply_respects_quota_without_losing_takeover_or_rejection(session):
    _, _, review_id, user_id = await pending(session)
    principal = await actor(session, user_id)
    await budgets.save(session, principal, body(0))
    await command(session, review_id, user_id, "takeover")
    before = await count(session, ThreadControlOperation)
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await command(session, review_id, user_id, "human_reply", "I can help with next steps.")
    assert await count(session, ThreadControlOperation) == before
    assert await count(session, AgentMessage) == 1
    await budgets.save(session, principal, body(1, revision=1, operation="raise"))
    _, result = await command(
        session, review_id, user_id, "human_reply", "I can help with next steps."
    )
    assert result["sent_message_id"]


async def test_review_approval_cannot_commit_without_delivery_capacity(session):
    _, _, review_id, user_id = await pending(session)
    review = await session.get(HumanReview, review_id)
    content = review.draft_content
    principal = await actor(session, user_id)
    await budgets.save(session, principal, body(0))
    with pytest.raises(budgets.MessageBudgetUnavailable):
        await review_service.approve(
            session, review_id=review_id, reviewer_user_id=user_id, reply_scope=SCOPE,
            approved_content=content,
        )
    review = await session.get(HumanReview, review_id)
    assert review.state == "pending" and review.sent_message_id is None
    assert await count(session, AgentMessage) == 1 and await count(session, ModelCall) == 1
    await review_service.reject(session, review_id=review_id, reviewer_user_id=user_id)
    assert (await session.get(HumanReview, review_id)).state == "rejected"


async def test_policy_api_is_private_versioned_and_cannot_assign_authority(session):
    client = await _agent(session)
    principal = await actor(session, client.owner_user_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def sessions():
        async with maker() as other:
            yield other

    app = create_app()
    app.dependency_overrides[get_session] = sessions
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get("/v1/message-budget")).status_code == 401
        headers = auth_headers(principal.auth_subject)
        response = await api.put("/v1/message-budget", headers=headers, json=body(1).model_dump())
        assert response.status_code == 200 and response.json()["current"]["revision"] == 1
        assert response.headers["Cache-Control"] == "no-store, private"
        forged = await api.put(
            "/v1/message-budget",
            headers=headers,
            json={**body(1).model_dump(), "owner_user_id": "another-owner"},
        )
        assert forged.status_code == 422
        page = await api.get("/v1/message-budget/versions?limit=1", headers=headers)
        assert page.json()["versions"][0]["max_messages"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"max_messages": True},
        {"max_messages": -1},
        {"max_messages": 1000001},
        {"expected_revision": True},
        {"client_operation_id": " "},
        {"grants_execution": True},
    ],
)
def test_message_limits_cannot_forge_or_coerce_authority(change):
    with pytest.raises(ValidationError):
        budgets.MessageBudgetCommand(**{**body(1).model_dump(), **change})
