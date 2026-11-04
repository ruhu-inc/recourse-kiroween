"""Inbound peer requests are handled by the recipient under its own policy."""
import pytest

from app.llm.mock_provider import MockProvider
from app.services import network_dispatch as nd
from tests.conftest import (
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


async def test_inbound_service_query_answered_automatically(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, msg = await inbound_request(session, personal=me, professional=firm, category="p")
    reply = await nd.dispatch_inbound(session, MockProvider(), message=msg,
                                      jurisdiction="j", category="p")
    assert reply.outcome == "answered"


async def test_inbound_review_request_opens_gate(session):
    _, firm, _, _ = await published_professional(
        session, action_modes={"review_request": "human_required"})
    me = await personal_agent(session)
    _, msg = await inbound_request(session, personal=me, professional=firm,
                                   message_type="review_request")
    reply = await nd.dispatch_inbound(session, MockProvider(), message=msg, jurisdiction="j")
    assert reply.outcome == "review_opened"


async def test_inbound_to_non_professional_rejected(session):
    me, other = await personal_agent(session), await personal_agent(session)
    _, msg = await inbound_request(session, personal=me, professional=other)
    with pytest.raises(nd.NotAProfessionalRecipientError):
        await nd.dispatch_inbound(session, MockProvider(), message=msg)
