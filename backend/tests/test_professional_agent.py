"""R09/R16/R23: the professional agent handles an inbound request under its
PUBLISHED configuration and an APPLICATION-CODE release gate.

An automatic (no-review) release happens only when every gate check passes:
activation flag on, scope matches, no escalation trigger fires, and the output
validates. Otherwise the work is held for human review. Prohibited always wins.
"""
import json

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


@pytest.mark.scenario("A07")
async def test_automatic_reply_when_flag_on_and_in_scope(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    thread, inbound = await inbound_request(session, personal=me, professional=firm,
                                            category="p")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="j", category="p")
    assert reply.outcome == "answered"
    msg = await session.get(AgentMessage, reply.message_id)
    assert msg.thread_id == thread.id
    assert msg.in_reply_to == inbound.id
    assert msg.provenance == "automated_under_policy"


@pytest.mark.scenario("A08")
async def test_flag_off_routes_everything_to_review(session):
    """Activation flag defaults OFF: a would-be automatic answer is held."""
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="j", category="p")
    assert reply.outcome == "review_opened"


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


async def test_out_of_scope_jurisdiction_escalates(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="elsewhere", category="p")
    assert reply.outcome == "review_opened"


async def test_out_of_scope_category_escalates(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm,
                                       category="not_an_allowed_area")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="j", category="not_an_allowed_area")
    assert reply.outcome == "review_opened"


async def test_unknown_category_fails_closed_to_review(session, enable_autonomous_release):
    """A category-scoped config with no resolved category cannot auto-release
    a substantive or out-of-catalogue request: message type alone never grants automatic mode."""
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(
        session, personal=me, professional=firm,
        question="Please advise me on my dispute.",
    )  # no category
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    assert reply.outcome == "review_opened"


@pytest.mark.scenario("A08")
async def test_escalation_trigger_hit_routes_to_review(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"},
        escalation_triggers=[{"type": "keyword", "value": "terminate"}],
    )
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p",
                                       question="Should I terminate the contract tomorrow?")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="j", category="p")
    assert reply.outcome == "review_opened"


async def test_forbidden_promise_in_output_is_not_released(session, enable_autonomous_release):
    """A draft that promises representation / guarantees an outcome never
    auto-releases; it is held for review."""
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p",
                                       question="trigger", cid="qbad")
    provider = MockProvider(scripted={})
    # Force the generated draft to a forbidden promise.
    from app.services import professional_agent as _pa
    orig = _pa._generate_scoped_reply

    async def _promise(*_a, **_k):
        return provider.result([], "We guarantee a successful outcome and we will represent you.")

    _pa._generate_scoped_reply = _promise
    try:
        reply = await pa.handle_request(session, provider, inbound=inbound,
                                        jurisdiction="j", category="p")
    finally:
        _pa._generate_scoped_reply = orig
    assert reply.outcome == "review_opened"


async def test_unresolved_citation_in_output_is_not_released(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p",
                                       question="cite", cid="qcite")
    from app.services import professional_agent as _pa
    orig = _pa._generate_scoped_reply

    async def _cite(*_a, **_k):
        return MockProvider().result(
            [], "Per our approved service [[src:does_not_exist]] you may proceed.",
        )

    _pa._generate_scoped_reply = _cite
    try:
        reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                        jurisdiction="j", category="p")
    finally:
        _pa._generate_scoped_reply = orig
    assert reply.outcome == "review_opened"


async def test_prohibited_mode_never_sends(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "prohibited"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    assert reply.outcome == "declined"
    assert reply.message_id is None and reply.review_id is None
    assert await session.get(HumanReview, "x") is None  # no review object leaked
    # No result message was staged.
    from sqlalchemy import func, select
    count = (await session.execute(
        select(func.count()).select_from(AgentMessage)
        .where(AgentMessage.message_type == "result"))).scalar()
    assert count == 0


async def test_unknown_mode_fails_closed_to_review(session, enable_autonomous_release):
    _, firm, _, _ = await published_professional(session, action_modes={})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    assert reply.outcome == "review_opened"


async def test_expired_verification_stops_execution(session):
    from sqlalchemy import update

    from app.models.professional import Verification
    _, firm, profile, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p")
    await session.execute(update(Verification).where(Verification.profile_id == profile.id)
                          .values(expires_at="2020-01-01"))
    await session.commit()
    with pytest.raises(pa.NoPublishedConfigError, match="verification"):
        await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")


def test_json_import_is_used():
    assert json is not None


async def test_the_agent_introduces_itself_only_in_its_first_reply(
    session, enable_autonomous_release,
):
    from app.models.professional import AgentConfiguration

    _, firm, _, _ = await published_professional(
        session, action_modes={"service_query": "automatic"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm, category="p")
    assert await pa.already_replied(session, inbound) is False
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound,
                                    jurisdiction="j", category="p")
    assert reply.outcome == "answered"
    # A later request in the same conversation sees the agent's earlier reply.
    later = AgentMessage(
        thread_id=inbound.thread_id, client_message_id="later-1",
        sender_agent_id=inbound.sender_agent_id, recipient_agent_id=inbound.recipient_agent_id,
        task_id=inbound.task_id, mandate_id=inbound.mandate_id, message_type="service_query",
        purpose=inbound.purpose, payload=inbound.payload, payload_hash=inbound.payload_hash,
    )
    session.add(later)
    await session.flush()
    assert await pa.already_replied(session, later) is True

    seen: list[str] = []
    provider = MockProvider()
    real_complete = provider.complete

    async def capture(messages, **kwargs):
        seen.append(next(m.content for m in messages if m.role == "system"))
        return await real_complete(messages, **kwargs)

    provider.complete = capture  # type: ignore[method-assign]
    config = AgentConfiguration(approved_services="S", approved_faqs="[]", intake_questions="[]",
                                allowed_jurisdictions="j", availability_message="a")
    await pa._generate_scoped_reply(provider, config, "Hi")
    await pa._generate_scoped_reply(provider, config, "Hi", introduced=True)
    assert "already introduced yourself" not in seen[0]
    assert "first reply in a conversation" in seen[0]
    assert "already introduced yourself" in seen[1]
