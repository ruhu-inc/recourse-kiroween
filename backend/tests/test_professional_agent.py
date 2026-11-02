"""R09/R16: the professional agent handles a specific inbound request under its
PUBLISHED configuration, and binds its reply or review gate to that request."""
import pytest

from app.llm.mock_provider import MockProvider
from app.models.network import AgentMessage, HumanReview
from app.services import professional_agent as pa
from tests.conftest import (
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


async def test_automatic_reply_is_bound_to_inbound(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    thread, inbound = await inbound_request(session, personal=me, professional=firm)
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    assert reply.outcome == "answered"
    msg = await session.get(AgentMessage, reply.message_id)
    assert msg.thread_id == thread.id
    assert msg.in_reply_to == inbound.id
    assert msg.provenance == "automated_under_policy"


async def test_review_gate_binds_thread_message_and_config(session):
    _, firm, _, config = await published_professional(
        session, action_modes={"review_request": "human_required"})
    me = await personal_agent(session)
    thread, inbound = await inbound_request(session, personal=me, professional=firm,
                                            message_type="review_request", question="Strategy?")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    gate = await session.get(HumanReview, reply.review_id)
    assert gate.thread_id == thread.id
    assert gate.originating_message_id == inbound.id
    assert gate.originating_payload_hash == inbound.payload_hash
    assert gate.configuration_id == config.id


async def test_out_of_scope_jurisdiction_escalates(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm)
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="elsewhere")
    assert reply.outcome == "review_opened"


async def test_unknown_mode_fails_closed_to_review(session):
    _, firm, _, _ = await published_professional(session, action_modes={})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm)
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    assert reply.outcome == "review_opened"


async def test_expired_verification_stops_execution(session):
    from sqlalchemy import update

    from app.models.professional import Verification
    _, firm, profile, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm)
    await session.execute(update(Verification).where(Verification.profile_id == profile.id)
                          .values(expires_at="2020-01-01"))
    await session.commit()
    with pytest.raises(pa.NoPublishedConfigError, match="verification"):
        await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
