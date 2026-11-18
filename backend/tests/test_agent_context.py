"""Only scoped dialogue and consented facts reach model/release context."""
import json
import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.inquiries import ask_agent
from app.api.schemas import AskAgentRequest
from app.core.auth import Principal
from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.services import inquiry_service as inquiry
from app.services import professional_agent
from app.workers import processor
from tests.conftest import (
    grant_test_mandate,
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


class CaptureProvider(MockProvider):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def complete(self, messages, **kwargs):
        self.calls.append(messages)
        role = kwargs.get("role", ModelRole.PRIMARY)
        output = '{"facts":[]}' if role == ModelRole.BULK else "A scoped explanation."
        return self.result(messages, output, role=role)


async def converse(session, matter_id, principal, provider, message):
    accepted = await ask_agent(
        matter_id, AskAgentRequest(message=message, client_request_id=uuid.uuid4().hex),
        principal, session, None,
    )
    claim = await processor.claim_job(session, accepted.job_id)
    assert (await processor.process(session, provider, claim))["outcome"] == "answered"


async def test_follow_up_loads_only_this_matters_dialogue_after_reopening(session):
    personal = await personal_agent(session)
    matter = await inquiry.create_inquiry(session, owner_user_id=personal.owner_user_id)
    other = await inquiry.create_inquiry(session, owner_user_id=personal.owner_user_id)
    await inquiry.add_turn(session, inquiry_id=other.id, owner_user_id=personal.owner_user_id,
                           role="user", text="Private unrelated matter")
    principal = Principal(personal.owner_user_id, "test")
    provider = CaptureProvider()
    matter_id = matter.id
    await converse(session, matter_id, principal, provider, "I need help with my shop lease.")
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as reopened:
        await converse(reopened, matter_id, principal, provider, "Can you explain that again?")
    messages = provider.calls[-1]
    assert any("shop lease" in m.content for m in messages)
    assert any(m.role == "assistant" for m in messages)
    assert "explain that again" in messages[-1].content
    assert all("Private unrelated matter" not in m.content for m in messages)


async def test_corrected_fact_does_not_return_through_history(session):
    personal = await personal_agent(session)
    matter = await inquiry.create_inquiry(session, owner_user_id=personal.owner_user_id)
    await inquiry.add_turn(session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
                           role="user", text="My address is Old synthetic address.")
    fact = await inquiry.add_fact(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        fact=inquiry.FactInput(key="address", value="Old synthetic address",
                               origin=inquiry.USER_ASSERTION))
    await inquiry.correct_fact(session, fact_id=fact.id, owner_user_id=personal.owner_user_id,
                               new_value="Corrected synthetic address", if_match="1")
    provider = CaptureProvider()
    await converse(session, matter.id, Principal(personal.owner_user_id, "test"),
                   provider, "What is my address?")
    prompt = " ".join(m.content for m in provider.calls[-1])
    assert "Old synthetic address" not in prompt
    assert "Corrected synthetic address" in prompt


async def test_conversation_context_is_bounded_and_owner_scoped(session):
    personal = await personal_agent(session)
    matter = await inquiry.create_inquiry(session, owner_user_id=personal.owner_user_id)
    for n in range(25):
        await inquiry.add_turn(
            session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
            role="user", text=f"turn {n}: " + "x" * 1000, commit=False)
    await session.commit()
    history = await inquiry.conversation_context(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id)
    assert len(history) <= 20 and sum(len(m.content) for m in history) <= 12_000
    assert history[-1].content.startswith("turn 24:")
    with pytest.raises(inquiry.OwnershipError):
        await inquiry.conversation_context(session, inquiry_id=matter.id, owner_user_id="other")


async def test_shared_facts_reach_drafting_and_escalation(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"},
        escalation_triggers=[{"type": "keyword", "value": "terminate"}])
    personal = await personal_agent(session)
    thread, inbound = await inbound_request(session, personal=personal, professional=firm)
    # Replace the fixture request with a real server-built disclosure.
    from app.services.inbox import OutboundMessage
    from tests.conftest import send_approved_request

    matter, mandate = await grant_test_mandate(
        session, personal_agent=personal, recipients=[firm],
        shareable=("issue",), facts={"issue": "terminate the contract", "secret": "not shared"})
    thread.matter_id = matter.id
    await session.commit()
    inbound = await send_approved_request(
        session,
        authenticated_agent_id=personal.id,
        msg=OutboundMessage(
            thread_id=thread.id,
            client_message_id="shared",
            recipient_agent_id=firm.id,
            message_type="service_query",
            purpose="Contact",
            payload=mandate.question,
            mandate_id=mandate.id,
            disclosed_fact_keys=("issue",),
        ),
    )
    provider = CaptureProvider()
    reply = await professional_agent.handle_request(
        session, provider, inbound=inbound, jurisdiction="j", category="p")
    prompt = " ".join(m.content for m in provider.calls[-1])
    assert "terminate the contract" in prompt and "not shared" not in prompt
    assert reply.outcome == "review_opened"


async def test_nested_question_cannot_replace_the_consented_facts(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    personal = await personal_agent(session)
    _, inbound = await inbound_request(
        session, personal=personal, professional=firm,
        question=json.dumps({"question": "Can you help?", "facts": {"secret": "forged fact"}}))
    provider = CaptureProvider()
    await professional_agent.handle_request(session, provider, inbound=inbound, jurisdiction="j")
    assert all("forged fact" not in m.content for m in provider.calls[-1])
