"""HTTP tests for the review inbox and decisions (R14)."""
import json
import uuid

import jwt
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import session as db_session
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.identity import AgentIdentity, User
from app.models.network import NetworkThread
from app.models.professional import Verification
from app.services import professional_agent as pa
from app.services import professional_service as prof
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def _auth(sub: str) -> dict[str, str]:
    token = jwt.encode({"sub": sub}, "dev-secret-key-for-local-tests-only-32b",
                       algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def ctx(session):
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override

    # Build a lawyer with a published firm agent + a pending review gate.
    lawyer_sub = "lawyer_" + uuid.uuid4().hex
    async with maker() as s:
        lawyer = User(auth_subject=lawyer_sub, display_name="Lawyer")
        s.add(lawyer)
        await s.flush()
        personal = AgentIdentity(agent_type="personal", owner_user_id=lawyer.id,
                                 display_name="PA")
        firm = AgentIdentity(agent_type="firm", owner_user_id=lawyer.id, display_name="Firm")
        s.add_all([personal, firm])
        await s.flush()
        profile = await prof.create_profile(s, owner_user_id=lawyer.id, display_name="Firm",
                                            jurisdictions=["j"], practice_areas=["p"],
                                            languages=["en"])
        s.add(Verification(profile_id=profile.id, check_type="bar", reviewer="ops",
                           state="verified"))
        await s.commit()
        config = await prof.draft_configuration(
            s, profile_id=profile.id, owner_user_id=lawyer.id, agent_id=firm.id,
            draft=prof.ConfigDraft(display_name="Firm", allowed_jurisdictions=["j"],
                                   practice_areas=["p"], approved_services="x",
                                   action_modes=json.dumps({"review_request": "human_required"})),
        )
        await prof.publish_configuration(s, config_id=config.id, owner_user_id=lawyer.id)
        thread = NetworkThread(initiator_agent_id=personal.id, recipient_agent_id=firm.id)
        s.add(thread)
        await s.commit()
        await pa.handle_request(s, MockProvider(), thread_id=thread.id,
                                professional_agent_id=firm.id, profile_id=profile.id,
                                request_type="review_request", question="strategy?",
                                jurisdiction="j", client_message_id="q1")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, lawyer_sub
    await engine.dispose()


async def test_review_inbox_and_approve(ctx):
    client, lawyer_sub = ctx
    inbox = await client.get("/v1/reviews/inbox", headers=_auth(lawyer_sub))
    assert inbox.status_code == 200
    reviews = inbox.json()["reviews"]
    assert len(reviews) == 1
    review = reviews[0]

    # Approve the exact draft content.
    r = await client.post(f"/v1/reviews/{review['review_id']}/approve",
                          headers=_auth(lawyer_sub),
                          json={"approved_content": review["draft_content"]})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "approved"
    assert r.json()["sent_message_id"] is not None

    # Inbox is now empty.
    inbox2 = await client.get("/v1/reviews/inbox", headers=_auth(lawyer_sub))
    assert inbox2.json()["reviews"] == []


async def test_edited_approval_returns_409(ctx):
    client, lawyer_sub = ctx
    review = (await client.get("/v1/reviews/inbox", headers=_auth(lawyer_sub))).json()["reviews"][0]
    r = await client.post(f"/v1/reviews/{review['review_id']}/approve",
                          headers=_auth(lawyer_sub),
                          json={"approved_content": "edited text"})
    assert r.status_code == 409
    assert r.json()["code"] == "review_state"


async def test_other_pro_cannot_see_inbox(ctx):
    client, _ = ctx
    other = "someone_" + uuid.uuid4().hex
    inbox = await client.get("/v1/reviews/inbox", headers=_auth(other))
    assert inbox.json()["reviews"] == []
