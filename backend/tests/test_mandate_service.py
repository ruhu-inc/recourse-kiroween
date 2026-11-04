"""Consented disclosure preview and mandate grant (R13, docs/08 section 5).

Exercises the service directly against the DB: a preview binds exactly what the
user would share, and the grant refuses when live state drifts from it.
"""
from app.models.professional import Verification
from app.services import mandate_service as ms
from tests.conftest import personal_agent, published_professional, requires_pg

pytestmark = requires_pg


async def _matter_with_jurisdiction(session, owner_user_id, *, jurisdiction="j", facts=None):
    from app.models.inquiry import Fact, Inquiry
    inq = Inquiry(owner_user_id=owner_user_id, topic="t", jurisdiction=jurisdiction)
    session.add(inq)
    await session.flush()
    for k, v in (facts or {}).items():
        session.add(Fact(inquiry_id=inq.id, key=k, value=v,
                         origin="user_assertion", confirmation_state="confirmed"))
    await session.commit()
    return inq


async def test_preview_resolves_only_confirmed_facts_and_owner(session):
    personal = await personal_agent(session)
    _, prof_agent, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter = await _matter_with_jurisdiction(
        session, personal.owner_user_id, facts={"topic": "contract"})
    pkg = await ms.create_preview(
        session, user_id=personal.owner_user_id, grantee_agent_id=personal.id,
        matter_id=matter.id, goal="g", question="Do you handle this?",
        recipient_agent_ids=[prof_agent.id],
        message_types=["service_query"], requested_fact_keys=["topic"],
        max_messages=6, max_hop_depth=0,
    )
    assert pkg.jurisdiction == "j"
    assert pkg.recipients[0].verified is True
    assert pkg.recipients[0].owner_display_name  # names the owner
    assert [f.key for f in pkg.shared_facts] == ["topic"]
    assert pkg.shared_facts[0].value == "contract"
    assert pkg.preview_hash


async def test_grant_matches_preview_exactly(session):
    personal = await personal_agent(session)
    _, prof_agent, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter = await _matter_with_jurisdiction(
        session, personal.owner_user_id, facts={"topic": "contract"})
    pkg = await ms.create_preview(
        session, user_id=personal.owner_user_id, grantee_agent_id=personal.id,
        matter_id=matter.id, goal="g", question="Do you handle this?",
        recipient_agent_ids=[prof_agent.id],
        message_types=["service_query"], requested_fact_keys=["topic"],
        max_messages=6, max_hop_depth=0,
    )
    mandate = await ms.grant_from_preview(
        session, user_id=personal.owner_user_id, preview_hash=pkg.preview_hash)
    assert mandate.state == "active"
    assert mandate.allowed_recipient_agent_ids == prof_agent.id
    assert mandate.shareable_fact_keys == "topic"
    # Single use: a second grant from the same preview is refused.
    try:
        await ms.grant_from_preview(
            session, user_id=personal.owner_user_id, preview_hash=pkg.preview_hash)
        raise AssertionError("expected StalePreviewError")
    except ms.StalePreviewError:
        pass


async def test_grant_refused_when_recipient_loses_verification(session):
    personal = await personal_agent(session)
    _, prof_agent, profile, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    matter = await _matter_with_jurisdiction(session, personal.owner_user_id)
    pkg = await ms.create_preview(
        session, user_id=personal.owner_user_id, grantee_agent_id=personal.id,
        matter_id=matter.id, goal="g", question="Do you handle this?",
        recipient_agent_ids=[prof_agent.id],
        message_types=["service_query"], requested_fact_keys=[],
        max_messages=6, max_hop_depth=0,
    )
    # The professional's verification is revoked AFTER the preview was shown.
    from sqlalchemy import select
    v = (await session.execute(
        select(Verification).where(Verification.profile_id == profile.id)
    )).scalars().first()
    v.state = "revoked"
    await session.commit()
    try:
        await ms.grant_from_preview(
            session, user_id=personal.owner_user_id, preview_hash=pkg.preview_hash)
        raise AssertionError("expected StalePreviewError")
    except ms.StalePreviewError:
        pass


async def test_preview_refuses_candidate_fact(session):
    personal = await personal_agent(session)
    _, prof_agent, _, _ = await published_professional(
        session, action_modes={"service_query": "human_required"})
    from app.models.inquiry import Fact, Inquiry
    inq = Inquiry(owner_user_id=personal.owner_user_id, topic="t", jurisdiction="j")
    session.add(inq)
    await session.flush()
    # A candidate (unconfirmed) fact must never be shareable.
    session.add(Fact(inquiry_id=inq.id, key="secret", value="x",
                     origin="extracted", confirmation_state="candidate"))
    await session.commit()
    try:
        await ms.create_preview(
            session, user_id=personal.owner_user_id, grantee_agent_id=personal.id,
            matter_id=inq.id, goal="g", question="Do you handle this?",
            recipient_agent_ids=[prof_agent.id],
            message_types=["service_query"], requested_fact_keys=["secret"],
            max_messages=6, max_hop_depth=0,
        )
        raise AssertionError("expected PreviewError")
    except ms.PreviewError:
        pass
