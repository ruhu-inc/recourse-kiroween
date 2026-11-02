"""R09/R16: an inbound peer service_query is handled by the recipient firm agent
under its own published policy — the two real agent sides connected over the
network, replies generated (mock provider), not scripted.
"""
import json
import uuid

import pytest

from app.llm.mock_provider import MockProvider
from app.models.identity import AgentIdentity, User
from app.models.network import NetworkThread
from app.models.professional import Verification
from app.services import network_dispatch as nd
from app.services import professional_service as prof
from app.services.inbox import OutboundMessage, send_message
from tests.conftest import grant_test_mandate, requires_pg

pytestmark = requires_pg


async def _setup(session, action_modes: dict):
    # User + their personal agent.
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="User")
    session.add(u)
    await session.flush()
    personal = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="PA")
    # A separate professional owner + firm agent.
    lawyer = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="Lawyer")
    session.add_all([personal, lawyer])
    await session.flush()
    firm = AgentIdentity(agent_type="firm", owner_user_id=lawyer.id, display_name="Firm")
    session.add(firm)
    await session.flush()
    profile = await prof.create_profile(
        session, owner_user_id=lawyer.id, display_name="Firm",
        jurisdictions=["configured_jurisdiction"], practice_areas=["services_contract"],
        languages=["en"],
    )
    session.add(Verification(profile_id=profile.id, check_type="bar", reviewer="ops",
                             state="verified"))
    await session.commit()
    config = await prof.draft_configuration(
        session, profile_id=profile.id, owner_user_id=lawyer.id, agent_id=firm.id,
        draft=prof.ConfigDraft(
            display_name="Firm", allowed_jurisdictions=["configured_jurisdiction"],
            practice_areas=["services_contract"], approved_services="Contract review",
            action_modes=json.dumps(action_modes),
        ),
    )
    await prof.publish_configuration(session, config_id=config.id, owner_user_id=lawyer.id)
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=firm.id)
    session.add(thread)
    await session.commit()
    return personal, firm, thread


async def test_inbound_service_query_answered_automatically(session):
    personal, firm, thread = await _setup(session, {"service_query": "automatic"})
    _, mandate = await grant_test_mandate(session, personal_agent=personal, recipients=[firm])
    msg = await send_message(session, authenticated_agent_id=personal.id, msg=OutboundMessage(
        thread_id=thread.id, client_message_id="q1", recipient_agent_id=firm.id,
        message_type="service_query", purpose="service query",
        payload="Do you handle services contracts in this jurisdiction?",
        mandate_id=mandate.id,
    ))
    reply = await nd.dispatch_inbound(session, MockProvider(), message=msg,
                                      jurisdiction="configured_jurisdiction")
    assert reply.outcome == "answered"
    assert reply.provenance == "automated_under_policy"


async def test_inbound_review_request_opens_gate(session):
    personal, firm, thread = await _setup(session, {"review_request": "human_required"})
    _, mandate = await grant_test_mandate(session, personal_agent=personal, recipients=[firm],
                                          message_types=("review_request",))
    msg = await send_message(session, authenticated_agent_id=personal.id, msg=OutboundMessage(
        thread_id=thread.id, client_message_id="q2", recipient_agent_id=firm.id,
        message_type="review_request", purpose="review request",
        payload="Advise my litigation strategy.", mandate_id=mandate.id,
    ))
    reply = await nd.dispatch_inbound(session, MockProvider(), message=msg,
                                      jurisdiction="configured_jurisdiction")
    assert reply.outcome == "review_opened"
    assert reply.review_id is not None


async def test_inbound_to_non_professional_rejected(session):
    # A personal-to-personal message cannot be dispatched to a professional handler.
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="U")
    session.add(u)
    await session.flush()
    p1 = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="P1")
    p2 = AgentIdentity(agent_type="personal", owner_user_id=u.id, display_name="P2")
    session.add_all([p1, p2])
    await session.flush()
    thread = NetworkThread(initiator_agent_id=p1.id, recipient_agent_id=p2.id)
    session.add(thread)
    await session.commit()
    _, mandate = await grant_test_mandate(session, personal_agent=p1, recipients=[p2])
    msg = await send_message(session, authenticated_agent_id=p1.id, msg=OutboundMessage(
        thread_id=thread.id, client_message_id="q3", recipient_agent_id=p2.id,
        message_type="service_query", purpose="hi", mandate_id=mandate.id,
    ))

    with pytest.raises(nd.NotAProfessionalRecipientError):
        await nd.dispatch_inbound(session, MockProvider(), message=msg)
