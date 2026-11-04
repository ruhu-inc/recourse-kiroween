"""R02 ownership + R11 memory lifecycle: candidate state, supersession, isolation."""
import uuid

import pytest

from app.models.identity import User
from app.services.inquiry_service import (
    CANDIDATE,
    CONFIRMED,
    EXTRACTED,
    SUPERSEDED,
    USER_ASSERTION,
    FactInput,
    OwnershipError,
    StaleRevisionError,
    add_fact,
    confirm_fact,
    correct_fact,
    create_inquiry,
    current_facts,
)
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _user(session) -> User:
    u = User(auth_subject="auth_" + uuid.uuid4().hex, display_name="U")
    session.add(u)
    await session.commit()
    return u


async def test_user_assertion_is_confirmed_extracted_is_candidate(session):
    """R11.2: extracted/inferred facts start candidate; user assertions confirmed."""
    u = await _user(session)
    inq = await create_inquiry(session, owner_user_id=u.id)
    asserted = await add_fact(
        session, inquiry_id=inq.id, owner_user_id=u.id,
        fact=FactInput(key="amount", value="500000", origin=USER_ASSERTION),
    )
    extracted = await add_fact(
        session, inquiry_id=inq.id, owner_user_id=u.id,
        fact=FactInput(key="landlord", value="Acme Ltd", origin=EXTRACTED),
    )
    assert asserted.confirmation_state == CONFIRMED
    assert extracted.confirmation_state == CANDIDATE


async def test_confirmed_only_view_excludes_candidates(session):
    u = await _user(session)
    inq = await create_inquiry(session, owner_user_id=u.id)
    await add_fact(session, inquiry_id=inq.id, owner_user_id=u.id,
                   fact=FactInput(key="a", value="1", origin=USER_ASSERTION))
    await add_fact(session, inquiry_id=inq.id, owner_user_id=u.id,
                   fact=FactInput(key="b", value="2", origin=EXTRACTED))
    confirmed = await current_facts(
        session, inquiry_id=inq.id, owner_user_id=u.id, confirmed_only=True
    )
    assert {f.key for f in confirmed} == {"a"}
    all_current = await current_facts(session, inquiry_id=inq.id, owner_user_id=u.id)
    assert {f.key for f in all_current} == {"a", "b"}


async def test_correction_supersedes_old_and_excludes_it(session):
    """R11.3: correcting a value removes the old value from current retrieval."""
    u = await _user(session)
    inq = await create_inquiry(session, owner_user_id=u.id)
    original = await add_fact(
        session, inquiry_id=inq.id, owner_user_id=u.id,
        fact=FactInput(key="amount", value="500000", origin=USER_ASSERTION),
    )
    rev_before = inq.revision
    corrected = await correct_fact(
        session, fact_id=original.id, owner_user_id=u.id, new_value="750000",
        if_match=str(original.version),
    )
    # New version links to old; old is superseded; inquiry revision bumped.
    assert corrected.supersedes_id == original.id
    assert corrected.version == original.version + 1
    await session.refresh(original)
    await session.refresh(inq)
    assert original.confirmation_state == SUPERSEDED
    assert inq.revision == rev_before + 1
    # Current retrieval returns only the corrected value.
    current = await current_facts(session, inquiry_id=inq.id, owner_user_id=u.id)
    values = {f.key: f.value for f in current}
    assert values["amount"] == "750000"
    assert all(f.value != "500000" for f in current)


async def test_cannot_correct_already_superseded(session):
    u = await _user(session)
    inq = await create_inquiry(session, owner_user_id=u.id)
    f = await add_fact(session, inquiry_id=inq.id, owner_user_id=u.id,
                       fact=FactInput(key="k", value="v1", origin=USER_ASSERTION))
    await correct_fact(session, fact_id=f.id, owner_user_id=u.id, new_value="v2",
                       if_match="1")
    with pytest.raises(StaleRevisionError):
        await correct_fact(session, fact_id=f.id, owner_user_id=u.id, new_value="v3",
                           if_match="1")


async def test_other_user_cannot_access_inquiry(session):
    """R02.4: ownership enforced regardless of supplied object id."""
    owner = await _user(session)
    attacker = await _user(session)
    inq = await create_inquiry(session, owner_user_id=owner.id)
    f = await add_fact(session, inquiry_id=inq.id, owner_user_id=owner.id,
                       fact=FactInput(key="secret", value="x", origin=USER_ASSERTION))
    with pytest.raises(OwnershipError):
        await current_facts(session, inquiry_id=inq.id, owner_user_id=attacker.id)
    with pytest.raises(OwnershipError):
        await correct_fact(session, fact_id=f.id, owner_user_id=attacker.id, new_value="y",
                           if_match="1")
    with pytest.raises(OwnershipError):
        await confirm_fact(session, fact_id=f.id, owner_user_id=attacker.id)
