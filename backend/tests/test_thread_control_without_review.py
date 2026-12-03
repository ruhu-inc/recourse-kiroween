"""Human control can precede machine review; it never invents a review approval."""
import uuid
from unittest.mock import ANY

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.models.durable import ApplicationStepCommit, AuthorityDecision, DurableTask, ModelCall
from app.models.identity import AgentIdentity, User
from app.models.network import AgentMessage, HumanReview, ThreadControlOperation
from app.services import review_service, task_projection, thread_control
from app.services.durable_step import StepRequest, _request_hash
from app.services.thread_control import ControlRequest
from app.workers import processor
from tests.conftest import SCOPE, auth_headers, requires_pg
from tests.test_api_network import client as client
from tests.test_model_budget import _work

pytestmark = requires_pg


def test_optional_pre_review_binding_preserves_the_recorded_review_intent_format():
    request = StepRequest(task_id="task", step_id="human.control:operation", input_hash="a" * 64,
        next_state="succeeded", fencing_token=1, expected_state_revision=0,
        review_id="review", review_actor_user_id="user", review_state="takeover",
        result_hash="b" * 64)
    # Frozen intent produced by the review-backed format before thread-only controls.
    assert _request_hash(request) == (
        "6b82fcc3cc4013226a75fbd7826bd8ddd83ed7f1f0abae13cb2f96853972b9c5")


async def unreviewed(session):
    _, task, claim = await _work(session)
    message = (await session.execute(select(AgentMessage))).scalar_one()
    professional = await session.get(AgentIdentity, message.recipient_agent_id)
    return message.thread_id, professional.owner_user_id, task.id, claim


async def command(session, thread_id, user_id, action, text="", *, request=None):
    if request is None:
        context = await thread_control.context_for_thread(session, thread_id, user_id)
        request = ControlRequest(uuid.uuid4().hex, action, context["revision"],
                                 context["exchange_hash"], context["originating_message_id"], text,
                                 reply_scope=SCOPE if action == "human_reply" else None)
    result = await thread_control.decide(session, None, user_id, request, thread_id=thread_id)
    return request, result


async def test_takeover_and_human_reply_before_any_machine_review(session):
    thread_id, user_id, task_id, claim = await unreviewed(session)
    source = await session.get(DurableTask, task_id)
    fence, revision = source.lease_fencing_token, source.state_revision
    request, taken = await command(session, thread_id, user_id, "takeover")
    assert taken["review_id"] is None
    assert (await command(session, thread_id, user_id, "takeover", request=request))[1] == taken
    await session.refresh(source)
    assert source.lease_fencing_token == fence and source.state_revision == revision
    outcome = await processor.process(session, MockProvider(), claim)
    assert outcome["outcome"] == "held_for_human"
    _, sent = await command(session, thread_id, user_id, "human_reply",
                            "A professional can discuss the available services.")
    assert sent["sent_message_id"] and sent["review_id"] is None
    _, resumed = await command(session, thread_id, user_id, "resume",
                               "The professional discussed service options, without a retainer.")
    assert resumed["control_revision"] == 3
    assert await session.scalar(select(func.count()).select_from(HumanReview)) == 0
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 0
    operations = list((await session.execute(select(ThreadControlOperation))).scalars())
    assert len(operations) == 3
    for operation in operations:
        step = await session.get(ApplicationStepCommit, operation.step_commit_id)
        assert operation.review_id is step.review_id is step.job_id is None
        assert step.projection_state == "projected"
        decision = await session.scalar(select(AuthorityDecision).where(
            AuthorityDecision.step_commit_id == step.id))
        assert decision.actor_agent_id != source.agent_id
        assert decision.action_type == "human_thread_control"


async def test_unassigned_user_cannot_take_over_before_a_review_exists(session):
    thread_id, _, task_id, _ = await unreviewed(session)
    client_user_id = (await session.get(DurableTask, task_id)).owner_user_id
    with pytest.raises(review_service.ReviewAuthorityError):
        await thread_control.context_for_thread(session, thread_id, client_user_id)
    with pytest.raises(review_service.ReviewAuthorityError):
        await thread_control.decide(session, None, client_user_id,
            ControlRequest("not-allowed", "takeover", 0, "a" * 64, "request"), thread_id=thread_id)
    assert await session.scalar(select(func.count()).select_from(ThreadControlOperation)) == 0


async def test_thread_control_retry_refreshes_a_role_revoked_in_another_session(session):
    thread_id, user_id, _, _ = await unreviewed(session)
    request, _ = await command(session, thread_id, user_id, "takeover")
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        await other.execute(update(AgentIdentity).where(
            AgentIdentity.owner_user_id == user_id).values(status="inactive"))
        await other.commit()
    with pytest.raises(review_service.ReviewAuthorityError):
        await command(session, thread_id, user_id, "takeover", request=request)
    assert await session.scalar(select(func.count()).select_from(ThreadControlOperation)) == 1


async def test_pre_review_lost_acknowledgement_recovers_without_duplicate_effect(
    session, monkeypatch,
):
    thread_id, user_id, _, _ = await unreviewed(session)
    context = await thread_control.context_for_thread(session, thread_id, user_id)
    request = ControlRequest(uuid.uuid4().hex, "takeover", context["revision"],
                             context["exchange_hash"], context["originating_message_id"])
    recover = task_projection.recover_control

    async def interrupted(*args):
        raise RuntimeError("synthetic lost control acknowledgement")

    monkeypatch.setattr(task_projection, "recover_control", interrupted)
    with pytest.raises(RuntimeError, match="synthetic lost"):
        await command(session, thread_id, user_id, "takeover", request=request)
    monkeypatch.setattr(task_projection, "recover_control", recover)
    _, recovered = await command(session, thread_id, user_id, "takeover", request=request)
    assert recovered["control_revision"] == 1
    assert await session.scalar(select(func.count()).select_from(ThreadControlOperation)) == 1
    assert await session.scalar(select(func.count()).select_from(HumanReview)) == 0


@pytest.mark.usefixtures("client")
async def test_professional_can_discover_and_control_an_unreviewed_conversation(request, session):
    http = request.getfixturevalue("client")
    thread_id, user_id, task_id, _ = await unreviewed(session)
    professional = await session.get(User, user_id)
    headers = auth_headers(professional.auth_subject)
    owner = await session.get(User, (await session.get(DurableTask, task_id)).owner_user_id)
    owner_headers = auth_headers(owner.auth_subject)
    await session.commit()
    path = f"/v1/professional-conversations/{thread_id}"
    assert (await http.get(path, headers=owner_headers)).status_code == 404
    assert (await http.get("/v1/professional-conversations", headers=owner_headers)).json() == {
        "conversations": []}
    found = (await http.get("/v1/professional-conversations", headers=headers)).json()
    assert found["conversations"] == [{"thread_id": thread_id, "subject": ANY,
                                       "agent_display_name": ANY,
                                       "agent_handle": ANY, "updated_at": ANY}]
    assert found["conversations"][0]["agent_display_name"]
    # The professional sees their published agent's handle beside its name (docs/14).
    assert found["conversations"][0]["agent_handle"]
    context = (await http.get(path, headers=headers)).json()
    assert context["review_id"] is None and context["can_reply"]
    response = await http.post(path, headers=headers, json={
        "operation_id": uuid.uuid4().hex, "action": "takeover", "expected_revision": 0,
        "exchange_hash": context["exchange_hash"],
        "originating_message_id": context["originating_message_id"],
    })
    assert response.status_code == 200, response.text
    assert response.json()["review_id"] is None
    held = (await http.get("/v1/human-conversations", headers=headers)).json()
    assert held["conversations"] == [{"review_id": None, "thread_id": thread_id, "revision": 1,
                                      "agent_display_name": ANY, "agent_handle": ANY,
                                      "subject": ANY, "updated_at": ANY}]
