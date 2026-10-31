"""R09/R16: professional-agent operation reasons over its PUBLISHED config.

Action modes drive behaviour; replies are generated via the provider (mock here),
not scripted. Out-of-scope escalates; no published config fails closed.
"""
import json
import uuid

import pytest

from app.llm.mock_provider import MockProvider
from app.models.identity import AgentIdentity, User
from app.models.network import HumanReview, NetworkThread
from app.models.professional import Verification
from app.services import professional_agent as pa
from app.services import professional_service as prof
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _published_firm(session, action_modes: dict):
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="Lawyer")
    session.add(u)
    await session.flush()
    firm_agent = AgentIdentity(agent_type="firm", owner_user_id=u.id, display_name="Firm")
    personal_agent = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="PA")
    session.add_all([firm_agent, personal_agent])
    await session.flush()
    profile = await prof.create_profile(
        session, owner_user_id=u.id, display_name="Firm",
        jurisdictions=["configured_jurisdiction"], practice_areas=["services_contract"],
        languages=["en"],
    )
    session.add(Verification(profile_id=profile.id, check_type="bar", reviewer="ops",
                             state="verified"))
    await session.commit()
    config = await prof.draft_configuration(
        session, profile_id=profile.id, owner_user_id=u.id, agent_id=firm_agent.id,
        draft=prof.ConfigDraft(
            display_name="Firm", allowed_jurisdictions=["configured_jurisdiction"],
            practice_areas=["services_contract"],
            approved_services="Contract review and consultation",
            approved_faqs='[{"q":"Do you review contracts?","a":"Yes."}]',
            action_modes=json.dumps(action_modes),
        ),
    )
    await prof.publish_configuration(session, config_id=config.id, owner_user_id=u.id)
    thread = NetworkThread(initiator_agent_id=personal_agent.id,
                           recipient_agent_id=firm_agent.id)
    session.add(thread)
    await session.commit()
    return profile, firm_agent, thread


async def test_automatic_mode_generates_scoped_reply(session):
    profile, firm, thread = await _published_firm(session, {"service_query": "automatic"})
    provider = MockProvider()
    reply = await pa.handle_request(
        session, provider, thread_id=thread.id, professional_agent_id=firm.id,
        profile_id=profile.id, request_type="service_query",
        question="Do you handle services contracts here?",
        jurisdiction="configured_jurisdiction", client_message_id="r1",
    )
    assert reply.outcome == "answered"
    assert reply.provenance == "automated_under_policy"
    assert reply.message_id is not None


async def test_human_required_opens_review_gate(session):
    profile, firm, thread = await _published_firm(session, {"review_request": "human_required"})
    provider = MockProvider()
    reply = await pa.handle_request(
        session, provider, thread_id=thread.id, professional_agent_id=firm.id,
        profile_id=profile.id, request_type="review_request",
        question="What's my best litigation strategy?",
        jurisdiction="configured_jurisdiction", client_message_id="r2",
    )
    assert reply.outcome == "review_opened"
    assert reply.review_id is not None
    gate = await session.get(HumanReview, reply.review_id)
    assert gate.state == "pending"
    assert len(gate.content_hash) == 64


async def test_out_of_scope_jurisdiction_escalates(session):
    profile, firm, thread = await _published_firm(session, {"service_query": "automatic"})
    provider = MockProvider()
    reply = await pa.handle_request(
        session, provider, thread_id=thread.id, professional_agent_id=firm.id,
        profile_id=profile.id, request_type="service_query",
        question="Do you handle this?", jurisdiction="some_other_jurisdiction",
        client_message_id="r3",
    )
    # Automatic mode but out-of-scope jurisdiction -> escalate, do not answer.
    assert reply.outcome == "review_opened"


async def test_unknown_request_type_fails_closed_to_review(session):
    profile, firm, thread = await _published_firm(session, {})  # no modes defined
    provider = MockProvider()
    reply = await pa.handle_request(
        session, provider, thread_id=thread.id, professional_agent_id=firm.id,
        profile_id=profile.id, request_type="service_query",
        question="anything", jurisdiction="configured_jurisdiction", client_message_id="r4",
    )
    assert reply.outcome == "review_opened"  # unknown mode -> human_required


async def test_no_published_config_fails(session):
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="L")
    session.add(u)
    await session.flush()
    firm = AgentIdentity(agent_type="firm", owner_user_id=u.id, display_name="F")
    personal = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="P")
    session.add_all([firm, personal])
    await session.flush()
    profile = await prof.create_profile(session, owner_user_id=u.id, display_name="F",
                                        jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=firm.id)
    session.add(thread)
    await session.commit()
    with pytest.raises(pa.NoPublishedConfigError):
        await pa.handle_request(
            session, MockProvider(), thread_id=thread.id, professional_agent_id=firm.id,
            profile_id=profile.id, request_type="service_query", question="q",
            jurisdiction=None, client_message_id="r5",
        )
