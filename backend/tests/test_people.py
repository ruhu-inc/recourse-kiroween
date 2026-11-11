"""People are shown by a name, never by their authentication subject."""
import uuid

from app.models.identity import AgentIdentity, User
from app.services import people
from app.services import professional_service as profiles
from tests.conftest import requires_pg

pytestmark = requires_pg


async def _user(session, display_name):
    subject = "user_" + uuid.uuid4().hex
    user = User(auth_subject=subject,
                display_name=subject if display_name is None else display_name)
    session.add(user)
    await session.flush()
    return user


async def test_a_subject_stored_as_a_name_is_never_shown(session):
    # Rows created before this change hold the subject; new rows hold nothing.
    for stored in (None, ""):
        user = await _user(session, stored)
        agent = AgentIdentity(agent_type="personal", owner_user_id=user.id,
                              display_name="Personal agent")
        session.add(agent)
        await session.flush()
        assert await people.person_name(session, user.id) is None
        assert await people.acting_person_name(session, user.id) == people.TEAM_MEMBER
        assert await people.owner_name(session, agent) == people.UNNAMED_OWNER


async def test_an_individual_professional_is_named_by_their_profile(session):
    user = await _user(session, None)
    profile = await profiles.create_profile(
        session, owner_user_id=user.id, display_name="Jane Doe Law",
        jurisdictions=["j"], practice_areas=["p"], languages=["en"])
    agent = await session.get(AgentIdentity, profile.agent_id)
    assert await people.owner_name(session, agent) == "Jane Doe Law"
    assert await people.acting_person_name(session, user.id) == "Jane Doe Law"


async def test_a_real_name_is_kept_and_missing_people_stay_missing(session):
    user = await _user(session, "Ada Obi")
    assert await people.person_name(session, user.id) == "Ada Obi"
    assert await people.acting_person_name(session, user.id) == "Ada Obi"
    assert await people.acting_person_name(session, None) is None
    assert await people.acting_person_name(session, "no-such-user") is None
