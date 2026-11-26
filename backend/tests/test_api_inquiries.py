"""HTTP API tests (R01, R02, R11) with dev-JWT auth.

Exercises the full stack: bearer auth -> principal resolution -> service -> DB.
Uses an unsigned dev token (environment=development) so no live Clerk is needed.
"""
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.db import session as db_session
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth

pytestmark = requires_pg






@pytest_asyncio.fixture
async def client(session):
    """App client sharing the test database engine/session factory."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override_session():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await engine.dispose()


async def test_coverage_is_honest_when_unactivated(client):
    r = await client.get("/v1/coverage")
    assert r.status_code == 200
    body = r.json()
    assert body["jurisdictions"] == []
    assert "not available" in body["note"]


async def test_create_and_summarise_inquiry(client):
    sub = "user_" + uuid.uuid4().hex
    r = await client.post("/v1/inquiries", headers=_auth(sub),
                          json={"jurisdiction": "configured_jurisdiction",
                                "topic": "services_contract", "conversation_language": "en"})
    assert r.status_code == 201
    inq = r.json()
    assert inq["jurisdiction"] == "configured_jurisdiction"

    # Add a user-asserted fact (confirmed) and an extracted one (candidate).
    await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(sub),
                      json={"key": "amount", "value": "500000", "origin": "user_assertion"})
    await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(sub),
                      json={"key": "landlord", "value": "Acme", "origin": "extracted"})

    s = await client.get(f"/v1/inquiries/{inq['id']}/summary", headers=_auth(sub))
    assert s.status_code == 200
    summary = s.json()
    assert {f["key"] for f in summary["confirmed_facts"]} == {"amount"}
    assert {f["key"] for f in summary["open_questions"]} == {"landlord"}


async def test_requires_auth(client):
    r = await client.post("/v1/inquiries", json={"topic": "x"})
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


async def test_other_user_cannot_read_summary(client):
    owner = "user_" + uuid.uuid4().hex
    attacker = "user_" + uuid.uuid4().hex
    r = await client.post("/v1/inquiries", headers=_auth(owner), json={"topic": "private"})
    inq_id = r.json()["id"]
    # Attacker gets 404 (not 403) — no enumeration (R02.4).
    s = await client.get(f"/v1/inquiries/{inq_id}/summary", headers=_auth(attacker))
    assert s.status_code == 404


async def test_fact_correction_via_patch(client):
    sub = "user_" + uuid.uuid4().hex
    r = await client.post("/v1/inquiries", headers=_auth(sub), json={"topic": "t"})
    inq_id = r.json()["id"]
    f = await client.post(f"/v1/inquiries/{inq_id}/facts", headers=_auth(sub),
                          json={"key": "amount", "value": "500000", "origin": "user_assertion"})
    fact_id = f.json()["id"]
    corrected = await client.patch(f"/v1/facts/{fact_id}",
                                   headers={**_auth(sub), "If-Match": "1"},
                                   json={"new_value": "750000"})
    assert corrected.status_code == 200
    assert corrected.json()["value"] == "750000"
    # Correcting the superseded original again returns 409.
    again = await client.patch(f"/v1/facts/{fact_id}",
                               headers={**_auth(sub), "If-Match": "1"},
                               json={"new_value": "900000"})
    assert again.status_code == 412
    assert again.json()["code"] == "precondition_failed"


async def test_ask_agent_is_durable_and_reply_is_owner_scoped(client, session):
    from app.llm.mock_provider import MockProvider
    from app.workers import processor

    sub = "user_" + uuid.uuid4().hex
    inq = (await client.post("/v1/inquiries", headers=_auth(sub),
                             json={"topic": "services_contract"})).json()
    r = await client.post(f"/v1/inquiries/{inq['id']}/messages", headers=_auth(sub),
                          json={"message": "My landlord kept my deposit.",
                                "client_request_id": "http-test-request"})
    assert r.status_code == 202, r.text
    accepted = r.json()
    assert accepted["reply"] is None and accepted["state"] == "queued"
    assert accepted["dispatch_state"] == "not_configured"
    claim = await processor.claim_job(session, accepted["job_id"])
    assert (await processor.process(session, MockProvider(), claim))["outcome"] == "answered"
    url = f"/v1/inquiries/{inq['id']}/requests/{accepted['request_id']}"
    response = await client.get(url, headers=_auth(sub))
    assert response.status_code == 200, response.text
    body = response.json()["reply"]
    assert body["text"]
    assert body["is_legal_authority"] is False  # no corpus wired
    assert body["model"].startswith("mock/")
    # Not collapsed into a confirmed "note"/"complaint" fact any more.
    assert body["confirmed_facts"] == []

    assert (await client.get(url, headers=_auth("different-owner"))).status_code == 404
    assert (await client.get(f"/v1/agent-network/jobs/{accepted['job_id']}",
                            headers=_auth(sub))).status_code == 404


async def test_patch_inquiry_sets_jurisdiction(client):
    sub = "u_" + uuid.uuid4().hex
    inq = (await client.post("/v1/inquiries", headers=_auth(sub),
                             json={"topic": "contract"})).json()
    assert inq["jurisdiction"] is None
    r = await client.patch(f"/v1/inquiries/{inq['id']}", headers=_auth(sub),
                           json={"jurisdiction": "lagos"})
    assert r.status_code == 200, r.text
    assert r.json()["jurisdiction"] == "lagos"
    # The summary reflects the new jurisdiction.
    s = await client.get(f"/v1/inquiries/{inq['id']}/summary", headers=_auth(sub))
    assert s.json()["inquiry"]["jurisdiction"] == "lagos"


async def test_patch_inquiry_rejects_other_user(client):
    owner = "u_" + uuid.uuid4().hex
    attacker = "u_" + uuid.uuid4().hex
    inq = (await client.post("/v1/inquiries", headers=_auth(owner),
                             json={"topic": "contract"})).json()
    r = await client.patch(f"/v1/inquiries/{inq['id']}", headers=_auth(attacker),
                           json={"jurisdiction": "lagos"})
    assert r.status_code == 404


async def test_the_chat_list_previews_the_first_message_but_never_a_forgotten_one(client, session):
    # On 2026-11-26 three of four chats were all listed as "New matter".
    from sqlalchemy import update

    from app.llm.mock_provider import MockProvider
    from app.models.conversation import ConversationTurn
    from app.workers import processor

    sub = "user_" + uuid.uuid4().hex
    inq = (await client.post("/v1/inquiries", headers=_auth(sub), json={})).json()
    accepted = (await client.post(f"/v1/inquiries/{inq['id']}/messages", headers=_auth(sub),
                                  json={"message": "My landlord kept my deposit.",
                                        "client_request_id": "preview-request"})).json()
    claim = await processor.claim_job(session, accepted["job_id"])
    await processor.process(session, MockProvider(), claim)

    listed = (await client.get("/v1/inquiries", headers=_auth(sub))).json()["matters"]
    assert [m["preview"] for m in listed] == ["My landlord kept my deposit."]

    await session.execute(update(ConversationTurn)
                          .where(ConversationTurn.inquiry_id == inq["id"])
                          .values(excluded_from_context=True))
    await session.commit()
    listed = (await client.get("/v1/inquiries", headers=_auth(sub))).json()["matters"]
    assert [m["preview"] for m in listed] == [None]
