"""R14 review: exact content, exact routing, current revisions, real authority.
Includes the reproduced defect: two matters between the same agents, where an
answer prepared for the second thread was delivered into the first."""
import pytest

from app.llm.mock_provider import MockProvider
from app.models.network import AgentMessage, HumanReview
from app.services import professional_agent as pa
from app.services import review_service as rv
from tests.conftest import (
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)

pytestmark = requires_pg


async def _gate(session, *, cid="q1", firm=None, lawyer=None, me=None):
    if firm is None:
        lawyer, firm, _, _ = await published_professional(
            session, action_modes={"review_request": "human_required"})
    me = me or await personal_agent(session)
    thread, inbound = await inbound_request(session, personal=me, professional=firm,
                                            message_type="review_request", cid=cid)
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    review = await session.get(HumanReview, reply.review_id)
    return lawyer, firm, me, thread, inbound, review


async def test_approve_sends_human_reviewed_reply_in_bound_thread(session):
    lawyer, _, me, thread, inbound, review = await _gate(session)
    out = await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                           approved_content=review.draft_content)
    msg = await session.get(AgentMessage, out.sent_message_id)
    assert msg.provenance == "human_reviewed"
    assert msg.thread_id == thread.id
    assert msg.in_reply_to == inbound.id
    assert msg.recipient_agent_id == me.id


async def test_two_matters_same_agents_route_to_correct_thread(session):
    """Reproduced defect: approval found 'the first thread' between the agents."""
    lawyer, firm, me, thread1, _, _ = await _gate(session, cid="first")
    _, _, _, thread2, inbound2, review2 = await _gate(session, cid="second", firm=firm,
                                                      lawyer=lawyer, me=me)
    assert thread1.id != thread2.id
    out = await rv.approve(session, review_id=review2.id, reviewer_user_id=lawyer.id,
                           approved_content=review2.draft_content)
    msg = await session.get(AgentMessage, out.sent_message_id)
    assert msg.thread_id == thread2.id
    assert msg.in_reply_to == inbound2.id


async def test_edited_content_invalidates(session):
    lawyer, *_, review = await _gate(session)
    with pytest.raises(rv.ReviewStateError, match="invalidated"):
        await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                         approved_content="edited")
    await session.refresh(review)
    assert review.state == rv.INVALIDATED


async def test_changed_configuration_invalidates(session):
    from app.models.professional import AgentConfiguration
    lawyer, *_, review = await _gate(session)
    cfg = await session.get(AgentConfiguration, review.configuration_id)
    cfg.status = "revoked"
    await session.commit()
    with pytest.raises(rv.ReviewStateError, match="no longer published"):
        await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                         approved_content=review.draft_content)


async def test_only_authorised_reviewer(session):
    from app.models.identity import User
    _, *_, review = await _gate(session)
    stranger = User(auth_subject="s_x", display_name="S")
    session.add(stranger)
    await session.commit()
    with pytest.raises(rv.ReviewAuthorityError):
        await rv.approve(session, review_id=review.id, reviewer_user_id=stranger.id,
                         approved_content=review.draft_content)


async def test_reject_sends_nothing_and_no_double_approval(session):
    lawyer, *_, review = await _gate(session)
    out = await rv.reject(session, review_id=review.id, reviewer_user_id=lawyer.id)
    assert out.sent_message_id is None
    with pytest.raises(rv.ReviewStateError, match="not pending"):
        await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                         approved_content=review.draft_content)
