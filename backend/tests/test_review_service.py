"""R14: human review binds to exact content; edit invalidates; approval sends
an attributed human_reviewed message; only the reviewing professional may decide.
"""
import json
import uuid

import pytest

from app.llm.mock_provider import MockProvider
from app.models.identity import AgentIdentity, User
from app.models.network import AgentMessage, NetworkThread
from app.models.professional import Verification
from app.services import professional_agent as pa
from app.services import professional_service as prof
from app.services import review_service as rv
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _held_review(session):
    """Produce a pending review gate via the real professional-agent operation."""
    user = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="User")
    lawyer = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="Lawyer")
    session.add_all([user, lawyer])
    await session.flush()
    personal = AgentIdentity(agent_type="personal", owner_user_id=user.id, display_name="PA")
    firm = AgentIdentity(agent_type="firm", owner_user_id=lawyer.id, display_name="Firm")
    session.add_all([personal, firm])
    await session.flush()
    profile = await prof.create_profile(session, owner_user_id=lawyer.id, display_name="Firm",
                                        jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    session.add(Verification(profile_id=profile.id, check_type="bar", reviewer="ops",
                             state="verified"))
    await session.commit()
    config = await prof.draft_configuration(
        session, profile_id=profile.id, owner_user_id=lawyer.id, agent_id=firm.id,
        draft=prof.ConfigDraft(display_name="Firm", allowed_jurisdictions=["j"],
                               practice_areas=["p"], approved_services="x",
                               action_modes=json.dumps({"review_request": "human_required"})),
    )
    await prof.publish_configuration(session, config_id=config.id, owner_user_id=lawyer.id)
    thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=firm.id)
    session.add(thread)
    await session.commit()
    reply = await pa.handle_request(
        session, MockProvider(), thread_id=thread.id, professional_agent_id=firm.id,
        profile_id=profile.id, request_type="review_request", question="strategy?",
        jurisdiction="j", client_message_id="q1",
    )
    return lawyer, firm, personal, reply.review_id


async def test_approve_sends_human_reviewed_message(session):
    from app.models.network import HumanReview
    lawyer, firm, personal, review_id = await _held_review(session)
    review = await session.get(HumanReview, review_id)
    outcome = await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer.id,
                               approved_content=review.draft_content)
    assert outcome.state == rv.APPROVED
    msg = await session.get(AgentMessage, outcome.sent_message_id)
    assert msg.provenance == "human_reviewed"
    assert msg.recipient_agent_id == personal.id


async def test_edited_content_invalidates_review(session):
    lawyer, firm, personal, review_id = await _held_review(session)
    with pytest.raises(rv.ReviewStateError, match="invalidated"):
        await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer.id,
                         approved_content="EDITED text the reviewer never saw")
    from app.models.network import HumanReview
    review = await session.get(HumanReview, review_id)
    assert review.state == rv.INVALIDATED


async def test_only_reviewing_professional_can_approve(session):
    from app.models.network import HumanReview
    lawyer, firm, personal, review_id = await _held_review(session)
    attacker = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="X")
    session.add(attacker)
    await session.commit()
    review = await session.get(HumanReview, review_id)
    with pytest.raises(rv.ReviewAuthorityError):
        await rv.approve(session, review_id=review_id, reviewer_user_id=attacker.id,
                         approved_content=review.draft_content)


async def test_reject_sends_nothing(session):
    lawyer, firm, personal, review_id = await _held_review(session)
    outcome = await rv.reject(session, review_id=review_id, reviewer_user_id=lawyer.id)
    assert outcome.state == rv.REJECTED
    assert outcome.sent_message_id is None


async def test_cannot_approve_twice(session):
    from app.models.network import HumanReview
    lawyer, firm, personal, review_id = await _held_review(session)
    review = await session.get(HumanReview, review_id)
    await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer.id,
                     approved_content=review.draft_content)
    with pytest.raises(rv.ReviewStateError, match="not pending"):
        await rv.approve(session, review_id=review_id, reviewer_user_id=lawyer.id,
                         approved_content=review.draft_content)
