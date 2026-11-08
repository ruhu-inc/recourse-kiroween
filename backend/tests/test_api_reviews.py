"""HTTP tests for the review inbox and decisions (R14)."""
import uuid
from datetime import timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import session as db_session
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.network import AgentMandate, HumanReview
from app.services import professional_agent as pa
from app.services import task_service
from tests.conftest import (
    SCOPE,  # noqa: E402
    TEST_DB_URL,
    inbound_request,
    personal_agent,
    published_professional,
    requires_pg,
)
from tests.conftest import (
    auth_headers as _auth,
)

pytestmark = requires_pg




@pytest_asyncio.fixture
async def ctx(session):
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override

    # A lawyer with a published firm agent and a real, bound pending review gate.
    async with maker() as s:
        lawyer, firm, _, _ = await published_professional(
            s, action_modes={"review_request": "human_required"})
        lawyer_sub = lawyer.auth_subject
        me = await personal_agent(s)
        _, inbound = await inbound_request(s, personal=me, professional=firm,
                                           message_type="review_request")
        await pa.handle_request(s, MockProvider(), inbound=inbound, jurisdiction="j")
        await s.commit()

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
                          json={"reply_scope": SCOPE, "approved_content": review["draft_content"]})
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
                          json={"reply_scope": SCOPE, "approved_content": "edited text"})
    assert r.status_code == 409
    assert r.json()["code"] == "review_state"


async def test_other_pro_cannot_see_inbox(ctx):
    client, _ = ctx
    other = "someone_" + uuid.uuid4().hex
    inbox = await client.get("/v1/reviews/inbox", headers=_auth(other))
    assert inbox.json()["reviews"] == []


@pytest.mark.parametrize("change", ["revoked", "expired", "reconsent", "paused",
                                    "configuration", "legacy", "recipient", "message_type"])
async def test_review_inbox_withholds_unavailable_content_without_deciding_it(ctx, session, change):
    client, lawyer_sub = ctx
    before = (await client.get("/v1/reviews/inbox", headers=_auth(lawyer_sub))).json()["reviews"][0]
    assert before["content_available"] and before["draft_content"]
    review = await session.get(HumanReview, before["review_id"])
    root = (await task_service.task_chain(session, review.task_id))[0]
    mandate = await session.get(AgentMandate, root.mandate_id)
    if change == "revoked":
        mandate.state = "revoked"
    elif change == "expired":
        mandate.expires_at = (await task_service.database_time(session) - timedelta(days=1)
                             ).date().isoformat()
    elif change == "reconsent":
        mandate.needs_reconsent = True
    elif change == "paused":
        root.state = "paused"
    elif change == "configuration":
        from app.models.professional import AgentConfiguration

        (await session.get(AgentConfiguration, review.configuration_id)).approved_services = (
            "Updated professional scope")
    elif change == "recipient":
        mandate.allowed_recipient_agent_ids = ""
    elif change == "message_type":
        mandate.allowed_message_types = "service_query"
    else:
        review.input_hash = None
    await session.commit()
    response = await client.get("/v1/reviews/inbox", headers=_auth(lawyer_sub))
    assert response.status_code == 200
    held = response.json()["reviews"][0]
    assert not held["content_available"] and held["hold_reason"]
    assert held["draft_content"] is held["content_hash"] is None
    assert before["draft_content"] not in response.text
    assert before["content_hash"] not in response.text
    assert await session.scalar(select(HumanReview.state).where(
        HumanReview.id == before["review_id"])) == "pending"
    if change in {"revoked", "expired", "reconsent", "recipient", "message_type"}:
        rejected = await client.post(f"/v1/reviews/{held['review_id']}/reject",
                                     headers=_auth(lawyer_sub))
        assert rejected.status_code == 200 and rejected.json()["state"] == "rejected"
