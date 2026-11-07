"""Conversational suggestions cannot establish jurisdiction without owner approval."""
import pytest

from app.models.inquiry import Fact, Inquiry
from app.services import inquiry_service as inquiries
from tests.conftest import personal_agent, requires_pg

pytestmark = requires_pg


async def proposed(session, value="Accra, Ghana"):
    personal = await personal_agent(session)
    matter = await inquiries.create_inquiry(session, owner_user_id=personal.owner_user_id)
    fact = await inquiries.add_fact(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        fact=inquiries.FactInput(key="jurisdiction", value=value, origin=inquiries.EXTRACTED),
    )
    return personal.owner_user_id, matter, fact


async def test_only_owner_confirmation_projects_candidate_into_matter(session):
    owner, matter, fact = await proposed(session)
    matter_id, fact_id = matter.id, fact.id
    revision = matter.revision
    assert matter.jurisdiction is None and fact.confirmation_state == inquiries.CANDIDATE
    await inquiries.confirm_fact(session, fact_id=fact_id, owner_user_id=owner)
    session.expunge_all()
    saved = await session.get(Inquiry, matter_id)
    assert saved.jurisdiction == "Accra, Ghana" and saved.revision == revision + 1
    assert (await session.get(Fact, fact_id)).confirmation_state == inquiries.CONFIRMED
    await inquiries.confirm_fact(session, fact_id=fact_id, owner_user_id=owner)
    assert saved.revision == revision + 1


async def test_rejection_or_wrong_owner_does_not_set_jurisdiction(session):
    owner, matter, fact = await proposed(session)
    with pytest.raises(inquiries.OwnershipError):
        await inquiries.confirm_fact(session, fact_id=fact.id, owner_user_id="someone-else")
    await inquiries.reject_fact(session, fact_id=fact.id, owner_user_id=owner)
    assert matter.jurisdiction is None
    with pytest.raises(inquiries.StaleRevisionError):
        await inquiries.confirm_fact(session, fact_id=fact.id, owner_user_id=owner)


async def test_conflicting_candidate_cannot_replace_confirmed_jurisdiction(session):
    owner, matter, fact = await proposed(session)
    await inquiries.confirm_fact(session, fact_id=fact.id, owner_user_id=owner)
    other = await inquiries.add_fact(
        session, inquiry_id=matter.id, owner_user_id=owner,
        fact=inquiries.FactInput(key="jurisdiction", value="Ontario, Canada",
                                 origin=inquiries.EXTRACTED),
    )
    with pytest.raises(inquiries.StaleRevisionError, match="correct"):
        await inquiries.confirm_fact(session, fact_id=other.id, owner_user_id=owner)
    assert matter.jurisdiction == "Accra, Ghana"
    assert other.confirmation_state == inquiries.CANDIDATE


async def test_correction_updates_matter_and_rolls_back_if_invalidation_fails(session, monkeypatch):
    owner, matter, fact = await proposed(session)
    await inquiries.confirm_fact(session, fact_id=fact.id, owner_user_id=owner)
    matter_id, fact_id = matter.id, fact.id

    async def unavailable(*args, **kwargs):
        raise inquiries.InvalidationError("synthetic failure")

    with monkeypatch.context() as patch:
        patch.setattr(inquiries, "_invalidate_dependents", unavailable)
        with pytest.raises(inquiries.InvalidationError):
            await inquiries.correct_fact(session, fact_id=fact_id, owner_user_id=owner,
                                         new_value="Ontario, Canada", if_match="1")
    assert (await session.get(Inquiry, matter_id)).jurisdiction == "Accra, Ghana"
    assert (await session.get(Fact, fact_id)).confirmation_state == inquiries.CONFIRMED
    new = await inquiries.correct_fact(session, fact_id=fact_id, owner_user_id=owner,
                                       new_value="Ontario, Canada", if_match="1")
    assert (await session.get(Inquiry, matter_id)).jurisdiction == "Ontario, Canada"
    assert new.version == 2


@pytest.mark.parametrize("value", ["", "   "])
async def test_empty_jurisdiction_cannot_be_confirmed(session, value):
    owner, matter, fact = await proposed(session, value=value)
    with pytest.raises(inquiries.StaleRevisionError, match="empty"):
        await inquiries.confirm_fact(session, fact_id=fact.id, owner_user_id=owner)
    assert matter.jurisdiction is None and fact.confirmation_state == inquiries.CANDIDATE
