"""R14 review: exact content, exact routing, current revisions, real authority.
Includes the reproduced defect: two matters between the same agents, where an
answer prepared for the second thread was delivered into the first."""
import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.mock_provider import MockProvider
from app.models.network import AgentMessage, HumanReview
from app.services import professional_agent as pa
from app.services import review_service as rv
from tests.conftest import (
    SCOPE,  # noqa: E402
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
                           reply_scope=SCOPE, approved_content=review.draft_content)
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
                           reply_scope=SCOPE, approved_content=review2.draft_content)
    msg = await session.get(AgentMessage, out.sent_message_id)
    assert msg.thread_id == thread2.id
    assert msg.in_reply_to == inbound2.id


@pytest.mark.scenario("A10")
async def test_edited_content_invalidates(session):
    lawyer, *_, review = await _gate(session)
    with pytest.raises(rv.ReviewStateError, match="invalidated"):
        await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                         reply_scope=SCOPE, approved_content="edited")
    await session.refresh(review)
    assert review.state == rv.INVALIDATED


@pytest.mark.scenario("A10")
async def test_changed_configuration_invalidates(session):
    from app.models.professional import AgentConfiguration
    lawyer, *_, review = await _gate(session)
    cfg = await session.get(AgentConfiguration, review.configuration_id)
    cfg.status = "revoked"
    await session.commit()
    with pytest.raises(rv.ReviewStateError, match="no longer published|No published configuration"):
        await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                         reply_scope=SCOPE, approved_content=review.draft_content)


@pytest.mark.scenario("A11")
async def test_only_authorised_reviewer(session):
    from app.models.identity import User
    _, *_, review = await _gate(session)
    stranger = User(auth_subject="s_x", display_name="S")
    session.add(stranger)
    await session.commit()
    with pytest.raises(rv.ReviewAuthorityError):
        await rv.approve(session, review_id=review.id, reviewer_user_id=stranger.id,
                         reply_scope=SCOPE, approved_content=review.draft_content)


async def test_reject_sends_nothing_and_no_double_approval(session):
    lawyer, *_, review = await _gate(session)
    out = await rv.reject(session, review_id=review.id, reviewer_user_id=lawyer.id)
    assert out.sent_message_id is None
    with pytest.raises(rv.ReviewStateError, match="not pending"):
        await rv.approve(session, review_id=review.id, reviewer_user_id=lawyer.id,
                         reply_scope=SCOPE, approved_content=review.draft_content)


async def test_failed_timeline_rolls_back_delivery_and_approval(session, monkeypatch):
    from app.services import inquiry_service

    lawyer, *_, review = await _gate(session)
    await session.commit()
    review_id, lawyer_id, content = review.id, lawyer.id, review.draft_content

    async def fail_timeline(*args, **kwargs):
        raise RuntimeError("timeline unavailable")

    monkeypatch.setattr(inquiry_service, "add_turn", fail_timeline)
    with pytest.raises(RuntimeError, match="timeline unavailable"):
        await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer_id,
                         reply_scope=SCOPE, approved_content=content)
    await session.rollback()
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as other:
        saved = await other.get(HumanReview, review_id)
        assert saved.state == rv.PENDING and saved.sent_message_id is None
        count = (await other.execute(select(func.count()).select_from(AgentMessage).where(
            AgentMessage.client_message_id == f"reviewed_{review_id}",
        ))).scalar_one()
        assert count == 0


async def test_reject_cannot_overtake_an_in_progress_approval(session, monkeypatch):
    from app.services import inquiry_service

    lawyer, *_, review = await _gate(session)
    await session.commit()
    review_id, lawyer_id, content = review.id, lawyer.id, review.draft_content
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    staged, allow_commit = asyncio.Event(), asyncio.Event()
    original = inquiry_service.add_turn

    async def pause_timeline(*args, **kwargs):
        turn = await original(*args, **kwargs)
        staged.set()
        await allow_commit.wait()
        return turn

    monkeypatch.setattr(inquiry_service, "add_turn", pause_timeline)

    async def approve():
        async with maker() as other:
            return await rv.approve(other, review_id=review_id, reviewer_user_id=lawyer_id,
                                    reply_scope=SCOPE, approved_content=content)

    async def reject():
        async with maker() as other:
            return await rv.reject(other, review_id=review_id, reviewer_user_id=lawyer_id)

    approving = asyncio.create_task(approve())
    await asyncio.wait_for(staged.wait(), timeout=5)
    rejecting = asyncio.create_task(reject())
    try:
        await asyncio.sleep(0.05)
        assert not rejecting.done()
    finally:
        allow_commit.set()
        outcomes = await asyncio.wait_for(
            asyncio.gather(approving, rejecting, return_exceptions=True), timeout=5)
    assert isinstance(outcomes[0], rv.ReviewOutcome)
    assert isinstance(outcomes[1], rv.ReviewStateError)
    await session.refresh(review)
    assert review.state == rv.APPROVED and review.sent_message_id is not None


async def test_prepare_only_draft_opens_a_review_a_lawyer_can_approve_and_send(session):
    """prepare_only never releases on its own: the agent's draft goes to the same
    exact human review as human_required, and only an approval sends it."""
    lawyer, firm, _, _ = await published_professional(
        session, action_modes={"review_request": "prepare_only"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm,
                                       message_type="review_request", cid="po")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    await session.commit()
    assert reply.outcome == "review_opened" and reply.review_id is not None
    assert reply.message_id is None and reply.private_draft_id is None
    review_id, lawyer_id, inbound_id = reply.review_id, lawyer.id, inbound.id
    review = await session.get(HumanReview, review_id)
    assert review.state == rv.PENDING
    sent = await session.scalar(select(func.count()).select_from(AgentMessage).where(
        AgentMessage.in_reply_to == inbound_id))
    assert sent == 0
    outcome = await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer_id,
                               reply_scope=SCOPE, approved_content=review.draft_content)
    assert outcome.state == rv.APPROVED and outcome.sent_message_id is not None

async def test_draft_with_an_unconfirmed_fee_is_refused_but_kept_for_editing(session):
    """An agent's draft that quotes a fee the firm never published cannot be
    approved. The refusal says why in plain words and leaves the review pending
    (readable, not invalidated) so the reviewer can take over and edit it."""
    import hashlib

    lawyer, firm, _, _ = await published_professional(
        session, action_modes={"review_request": "human_required"})
    me = await personal_agent(session)
    _, inbound = await inbound_request(session, personal=me, professional=firm,
                                       message_type="review_request", cid="fee")
    reply = await pa.handle_request(session, MockProvider(), inbound=inbound, jurisdiction="j")
    await session.commit()
    review = await session.get(HumanReview, reply.review_id)
    invented = "A first consultation costs 25,000 naira."
    review.draft_content = invented
    review.content_hash = hashlib.sha256(invented.encode()).hexdigest()
    review_id, lawyer_id = review.id, lawyer.id
    await session.commit()

    entry = await rv.inbox_view(session, review_id, lawyer_id)
    assert entry is not None and entry.content_available
    assert entry.draft_content == invented
    assert entry.hold_reason and "fee" in entry.hold_reason

    with pytest.raises(rv.ReviewChecksFailed) as refused:
        await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer_id,
                         reply_scope=SCOPE, approved_content=invented)
    assert refused.value.reason == "output_unconfirmed_fee"
    assert "published services" in str(refused.value)
    review = await session.get(HumanReview, review_id, populate_existing=True)
    assert review.state == rv.PENDING and review.sent_message_id is None
