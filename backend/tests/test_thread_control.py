"""Thread-scoped human control with synthetic content and real application persistence."""
import asyncio
import json
import uuid
from dataclasses import replace

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    ProcessingJob,
)
from app.models.identity import AgentIdentity
from app.models.network import (
    AgentMandate,
    AgentMessage,
    HumanReview,
    ProfessionalThreadControl,
    ThreadControlOperation,
)
from app.services import inbox, review_service, task_projection, task_service, thread_control
from app.services.thread_control import ControlRequest
from app.workers import processor
from tests.conftest import SCOPE, requires_pg
from tests.test_model_budget import _work
from tests.test_task_tree import _request

pytestmark = requires_pg


async def pending(session):
    root, task, claim = await _work(session)
    root_id, task_id = root.id, task.id
    outcome = await processor.process(session, MockProvider(), claim)
    review = await session.get(HumanReview, outcome["review_id"])
    from app.models.identity import AgentIdentity
    agent = await session.get(AgentIdentity, review.reviewer_agent_id)
    return root_id, task_id, review.id, agent.owner_user_id


async def command(session, review_id, user_id, action, text="", *, request=None):
    if request is None:
        context = await thread_control.context(session, review_id, user_id)
        request = ControlRequest(uuid.uuid4().hex, action, context["revision"],
                                 context["exchange_hash"], context["originating_message_id"], text,
                                 reply_scope=SCOPE if action == "human_reply" else None)
    outcome = await thread_control.decide(session, review_id, user_id, request)
    return request, outcome


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def test_takeover_human_reply_and_explicit_summary_return_are_persistent(session):
    root_id, task_id, review_id, user_id = await pending(session)
    source = await session.get(DurableTask, task_id)
    fence, revision = source.lease_fencing_token, source.state_revision
    request, taken = await command(session, review_id, user_id, "takeover")
    assert taken["action"] == "takeover" and taken["control_revision"] == 1
    assert (await session.get(DurableTask, task_id)).lease_fencing_token == fence
    assert (await session.get(DurableTask, task_id)).state_revision == revision
    assert (await session.get(HumanReview, review_id)).state == "invalidated"
    assert (await command(session, review_id, user_id, "takeover", request=request))[1] == taken
    _, sent = await command(session, review_id, user_id, "human_reply",
                            "I can discuss the next steps.")
    message = await session.get(AgentMessage, sent["sent_message_id"])
    assert message.provenance == "human_authored"
    assert message.payload == '{"text": "I can discuss the next steps."}'
    _, resumed = await command(session, review_id, user_id, "resume",
                               "The professional discussed service options with the client.")
    assert resumed["control_revision"] == 3
    context = await thread_control.context(session, review_id, user_id)
    control = await session.get(ProfessionalThreadControl, context["thread_id"])
    assert control.mode == "agent" and control.handoff_exchange_hash
    assert "professional discussed" in await thread_control.handoff(session, context["thread_id"])
    operations = list((await session.execute(select(ThreadControlOperation))).scalars())
    assert len(operations) == 3 and await count(session, ModelCall) == 1
    for operation in operations:
        task = await session.get(DurableTask, operation.task_id)
        assert task.parent_task_id is task.mandate_id is None
        assert task.max_messages == task.max_tokens == task.max_cost_usd_nanos == 0
        assert task.state == "succeeded" and operation.step_commit_id is not None
    assert (await session.get(DurableTask, root_id)).state == "queued"


async def test_automatic_reply_path_cannot_bypass_a_human_hold(session):
    _, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    review = await session.get(HumanReview, review_id)
    with pytest.raises(thread_control.HumanControlActive):
        await inbox.stage_message(session, authenticated_agent_id=review.reviewer_agent_id,
            msg=inbox.OutboundMessage(
                thread_id=review.thread_id, recipient_agent_id=review.recipient_agent_id,
                client_message_id="bypass", message_type="result", purpose="automated reply",
                payload='{"text":"must not be sent"}', in_reply_to=review.originating_message_id,
            ))
    await session.rollback()
    assert await count(session, AgentMessage) == 1


@pytest.mark.scenario("A15")
@pytest.mark.parametrize("return_control", [False, True])
async def test_takeover_during_inference_retains_usage_and_blocks_the_late_reply(
    session, return_control,
):
    root_id, _, review_id, user_id = await pending(session)
    review = await session.get(HumanReview, review_id)
    origin = await session.get(AgentMessage, review.originating_message_id)
    from app.models.identity import AgentIdentity
    from app.models.network import AgentMandate, NetworkThread
    personal = await session.get(AgentIdentity, origin.sender_agent_id)
    professional = await session.get(AgentIdentity, origin.recipient_agent_id)
    mandate = await session.get(AgentMandate, origin.mandate_id)
    conversation = await session.get(NetworkThread, origin.thread_id)
    message = await inbox.send_message(session, **_request(
        personal, professional, mandate, conversation, cid="followup", task_id=root_id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    job_id = job.id
    claim = await processor.claim_job(session, job_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    started, finish = asyncio.Event(), asyncio.Event()

    class Waiting(MockProvider):
        async def complete(self, messages, **kwargs):
            started.set()
            await finish.wait()
            return self.result(messages, "A completed response that must remain held.")

    async def process():
        async with maker() as other:
            return await processor.process(other, Waiting(), claim)

    running = asyncio.create_task(process())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        await command(session, review_id, user_id, "takeover")
        if return_control:
            await command(session, review_id, user_id, "resume", "A reviewed human handoff.")
    finally:
        finish.set()
    outcome = await asyncio.wait_for(running, timeout=10)
    assert outcome["outcome"] == ("failed" if return_control else "held_for_human")
    if return_control:
        assert "context changed" in outcome["reason"]
    assert await count(session, AgentMessage) == 2  # only the two user requests
    assert await count(session, ModelCall) == 2
    assert (await session.get(ProcessingJob, job_id, populate_existing=True)).state == (
        "failed" if return_control else "done")
    assert await count(session, ApplicationStepCommit) == (4 if return_control else 3)
    if not return_control:
        _, sent = await command(session, review_id, user_id, "human_reply",
                                "A human response after the late model result was held.")
        assert sent["sent_message_id"]


@pytest.mark.parametrize("change", ["revision", "exchange", "operation"])
async def test_stale_or_repurposed_commands_do_not_write(session, change):
    _, _, review_id, user_id = await pending(session)
    request, _ = await command(session, review_id, user_id, "takeover")
    if change == "operation":
        request = replace(request, action="human_reply", text="A different action",
                          reply_scope=SCOPE)
    else:
        context = await thread_control.context(session, review_id, user_id)
        request = ControlRequest(uuid.uuid4().hex, "resume", context["revision"],
                                 context["exchange_hash"], context["originating_message_id"],
                                 "An approved summary.")
        request = (replace(request, expected_revision=0) if change == "revision"
                   else replace(request, exchange_hash="0" * 64))
    with pytest.raises(thread_control.ControlConflict):
        await command(session, review_id, user_id, request.action, request=request)
    assert await count(session, ThreadControlOperation) == 1
    assert await count(session, AgentMessage) == 1
    assert (await thread_control.context(session, review_id, user_id))["mode"] == "human"


@pytest.mark.parametrize("action", ["human_reply", "resume"])
async def test_client_permission_revocation_hides_content_and_holds_positive_actions(
    session, action,
):
    root_id, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    context = await thread_control.context(session, review_id, user_id)
    request = ControlRequest(uuid.uuid4().hex, action, context["revision"],
                             context["exchange_hash"], context["originating_message_id"],
                             "A reply or handoff that must remain held.",
                             "service_information" if action == "human_reply" else None)
    root = await session.get(DurableTask, root_id)
    mandate = await session.get(AgentMandate, root.mandate_id)
    mandate.state = "revoked"
    await session.commit()
    context = await thread_control.context(session, review_id, user_id)
    assert not context["can_reply"] and context["messages"] == []
    with pytest.raises(thread_control.ControlConflict):
        await command(session, review_id, user_id, action, request=request)
    assert await count(session, ThreadControlOperation) == 1
    assert await count(session, AgentMessage) == 1


async def test_role_revocation_blocks_even_a_replayed_control_command(session):
    _, _, review_id, user_id = await pending(session)
    request, _ = await command(session, review_id, user_id, "takeover")
    review = await session.get(HumanReview, review_id)
    professional = await session.get(AgentIdentity, review.reviewer_agent_id)
    professional.status = "inactive"
    await session.commit()
    with pytest.raises(review_service.ReviewAuthorityError):
        await command(session, review_id, user_id, "takeover", request=request)
    assert await count(session, ThreadControlOperation) == 1


async def test_reply_crash_rolls_back_message_control_revision_and_operation(session, monkeypatch):
    _, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    apply = thread_control._apply

    async def interrupted(*args):
        await apply(*args)
        raise RuntimeError("synthetic crash before reply commit")

    monkeypatch.setattr(thread_control, "_apply", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await command(session, review_id, user_id, "human_reply", "A human reply.")
    assert await count(session, ThreadControlOperation) == 1
    assert await count(session, AgentMessage) == 1
    assert (await thread_control.context(session, review_id, user_id))["revision"] == 1


async def test_lost_acknowledgement_recovers_progress_without_sending_twice(session, monkeypatch):
    _, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    context = await thread_control.context(session, review_id, user_id)
    request = ControlRequest(uuid.uuid4().hex, "human_reply", context["revision"],
                             context["exchange_hash"], context["originating_message_id"],
                             "The professional's actual response.", "service_information")
    recover = task_projection.recover_review

    async def interrupted(*args):
        raise RuntimeError("synthetic lost acknowledgement")

    monkeypatch.setattr(task_projection, "recover_review", interrupted)
    with pytest.raises(RuntimeError, match="synthetic lost acknowledgement"):
        await command(session, review_id, user_id, "human_reply", request=request)
    monkeypatch.setattr(task_projection, "recover_review", recover)
    _, replay = await command(session, review_id, user_id, "human_reply", request=request)
    assert replay["sent_message_id"] and await count(session, AgentMessage) == 2
    assert await count(session, ThreadControlOperation) == 2
    context = await thread_control.context(session, review_id, user_id)
    assert context["messages"][-1]["provenance"] == "human_authored"
    assert context["messages"][-1]["author_display_name"] == "Lawyer"
    operation = (await session.execute(select(ThreadControlOperation).where(
        ThreadControlOperation.result_message_id == replay["sent_message_id"],
    ))).scalar_one()
    step = await session.get(ApplicationStepCommit, operation.step_commit_id)
    decision = (await session.execute(select(AuthorityDecision).where(
        AuthorityDecision.step_commit_id == step.id,
    ))).scalar_one()
    assert request.text not in step.output_snapshot and request.text not in decision.snapshot
    assert json.loads(decision.snapshot)["permitted_effects"] == ["human_reply"]


async def test_return_uses_approved_summary_without_resending_the_old_draft(session):
    root_id, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    summary = "The client asked for a service overview, not an instruction to accept a retainer."
    await command(session, review_id, user_id, "resume", summary)
    assert await count(session, AgentMessage) == 1 and await count(session, ModelCall) == 1
    review = await session.get(HumanReview, review_id)
    origin = await session.get(AgentMessage, review.originating_message_id)
    from app.models.network import NetworkThread

    message = await inbox.send_message(session, **_request(
        await session.get(AgentIdentity, origin.sender_agent_id),
        await session.get(AgentIdentity, origin.recipient_agent_id),
        await session.get(AgentMandate, origin.mandate_id),
        await session.get(NetworkThread, origin.thread_id), cid="after-return", task_id=root_id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    prompts = []

    class Capture(MockProvider):
        async def complete(self, messages, **kwargs):
            prompts.extend(m.content for m in messages)
            return self.result(messages, "A new service overview.")

    outcome = await processor.process(session, Capture(), claim)
    assert outcome["outcome"] == "review_opened"
    assert any(summary in text and "not independently verified legal authority" in text
               for text in prompts)
    assert await count(session, AgentMessage) == 2 and await count(session, ModelCall) == 2


@pytest.mark.parametrize("change", ["verification", "forbidden_output"])
async def test_human_reply_does_not_override_current_professional_checks(session, change):
    _, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    if change == "verification":
        from app.models.professional import Verification

        record = (await session.execute(select(Verification))).scalar_one()
        record.state = "revoked"
        await session.commit()
        text = "A service overview."
    else:
        # A professional's own words skip the AI promise and fee backstops
        # (manual test K3), but structural checks still apply to them.
        text = "See [[src:never_given]] for the details."
    with pytest.raises(thread_control.ControlConflict):
        await command(session, review_id, user_id, "human_reply", text)
    assert await count(session, AgentMessage) == 1
    assert await count(session, ThreadControlOperation) == 1


async def test_real_new_message_makes_an_approved_summary_request_stale(session):
    root_id, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    context = await thread_control.context(session, review_id, user_id)
    request = ControlRequest(uuid.uuid4().hex, "resume", context["revision"],
                             context["exchange_hash"], context["originating_message_id"],
                             "A summary prepared before the next message.")
    review = await session.get(HumanReview, review_id)
    origin = await session.get(AgentMessage, review.originating_message_id)
    from app.models.network import NetworkThread

    await inbox.send_message(session, **_request(
        await session.get(AgentIdentity, origin.sender_agent_id),
        await session.get(AgentIdentity, origin.recipient_agent_id),
        await session.get(AgentMandate, origin.mandate_id),
        await session.get(NetworkThread, origin.thread_id), cid="new-information", task_id=root_id))
    with pytest.raises(thread_control.ControlConflict, match="new conversation messages"):
        await command(session, review_id, user_id, "resume", request=request)
    assert (await thread_control.context(session, review_id, user_id))["mode"] == "human"
    assert await count(session, AgentMessage) == 2


async def test_takeover_does_not_block_a_second_firm_under_the_same_client_task(session):
    root_id, _, review_id, user_id = await pending(session)
    root = await session.get(DurableTask, root_id)
    mandate = await session.get(AgentMandate, root.mandate_id)
    from app.models.network import NetworkThread
    from tests.conftest import published_professional

    _, second, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    mandate.allowed_recipient_agent_ids += "," + second.id
    thread = NetworkThread(initiator_agent_id=root.agent_id,
                           recipient_agent_id=second.id, matter_id=root.matter_id)
    session.add(thread)
    await session.commit()
    personal = await session.get(AgentIdentity, root.agent_id)
    sibling = await task_service.create(session, owner_user_id=root.owner_user_id,
        agent_id=personal.id, matter_id=root.matter_id, parent_task_id=root.id,
        recipient_agent_id=second.id, goal="Collect a second firm's service options",
        max_messages=1, max_hop_depth=1)
    message = await inbox.send_message(session, **_request(
        personal, second, mandate, thread, cid="other-firm", task_id=sibling.id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    claim = await processor.claim_job(session, job.id)
    await session.refresh(sibling)
    fence, revision = sibling.lease_fencing_token, sibling.state_revision
    await command(session, review_id, user_id, "takeover")
    await session.refresh(sibling)
    assert sibling.lease_fencing_token == fence and sibling.state_revision == revision
    outcome = await processor.process(session, MockProvider(), claim)
    assert outcome["outcome"] == "review_opened"
    assert (await thread_control.context(session, review_id, user_id))["mode"] == "human"
    assert await count(session, ModelCall) == 2


async def test_new_request_during_takeover_waits_for_a_human_without_model_work(session):
    root_id, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    review = await session.get(HumanReview, review_id)
    origin = await session.get(AgentMessage, review.originating_message_id)
    from app.models.network import NetworkThread

    message = await inbox.send_message(session, **_request(
        await session.get(AgentIdentity, origin.sender_agent_id),
        await session.get(AgentIdentity, origin.recipient_agent_id),
        await session.get(AgentMandate, origin.mandate_id),
        await session.get(NetworkThread, origin.thread_id), cid="during-takeover", task_id=root_id))
    job = await processor.enqueue_for_message(session, message, "j", "p")
    await session.commit()
    claim = await processor.claim_job(session, job.id)

    class MustNotGenerate(MockProvider):
        async def complete(self, *args, **kwargs):
            raise AssertionError("human control must not call a model")

    outcome = await processor.process(session, MustNotGenerate(), claim)
    assert outcome["outcome"] == "held_for_human"
    assert await count(session, ModelCall) == 1
    assert await count(session, HumanReview) == 1  # no new machine draft
    assert (await session.get(DurableTask, root_id, populate_existing=True)).state == (
        "waiting_for_lawyer")
    assert (await thread_control.context(session, review_id, user_id))["can_reply"]
    _, sent = await command(session, review_id, user_id, "human_reply", "A human-authored answer.")
    assert sent["sent_message_id"]


async def test_new_permission_does_not_reveal_history_from_a_revoked_request(session):
    root_id, _, review_id, user_id = await pending(session)
    await command(session, review_id, user_id, "takeover")
    root = await session.get(DurableTask, root_id)
    old = await session.get(AgentMandate, root.mandate_id)
    old.state = "revoked"
    review = await session.get(HumanReview, review_id)
    from app.models.network import NetworkThread

    thread = await session.get(NetworkThread, review.thread_id)
    renewed = AgentMandate(grantor_user_id=root.owner_user_id, grantee_agent_id=root.agent_id,
        matter_id=root.matter_id, goal="New service question",
        question="What services are available?",
        allowed_recipient_agent_ids=thread.recipient_agent_id,
        allowed_message_types="service_query", shareable_fact_keys="jurisdiction", max_messages=2)
    session.add(renewed)
    await session.commit()
    from tests.conftest import send_approved_request

    await send_approved_request(session, **_request(
        await session.get(AgentIdentity, root.agent_id),
        await session.get(AgentIdentity, thread.recipient_agent_id), renewed, thread,
        cid="renewed"))
    context = await thread_control.context(session, review_id, user_id)
    assert context["can_reply"] and len(context["messages"]) == 2
    assert context["messages"][0]["text"] == "Access to this message is no longer available."
    assert "What services are available?" in context["messages"][1]["text"]
