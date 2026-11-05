"""HTTP tests for network + durable-task endpoints (R10, R12, R13, R22).
Owner-scoped authority throughout; cancellation is owner control authority.
Mandates are granted only from a confirmed disclosure preview.
"""
import asyncio
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.db import session as db_session
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth

pytestmark = requires_pg

OPERATOR = "operator_net"


@pytest_asyncio.fixture
async def client(session, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    monkeypatch.setenv("OPERATOR_SUBJECTS", OPERATOR)
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await engine.dispose()
    get_settings.cache_clear()


async def _publish_professional(client, name="Firm", jurisdictions=("lagos",)) -> dict:
    """Provision a verified, published professional agent exactly as the console
    does. Returns {sub, profile_id, agent_id}."""
    sub = "lawyer_" + uuid.uuid4().hex
    prof = (await client.post("/v1/profiles", headers=_auth(sub), json={
        "display_name": name, "jurisdictions": list(jurisdictions),
        "practice_areas": ["contract"], "languages": ["en"]})).json()
    ev = (await client.post(f"/v1/profiles/{prof['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR),
                      json={"approve": True, "expires_at": "2099-01-01"})
    cfg = (await client.post(f"/v1/agents/{prof['id']}/versions", headers=_auth(sub), json={
        "display_name": name, "allowed_jurisdictions": list(jurisdictions),
        "practice_areas": ["contract"], "approved_services": "Contract review",
        "action_modes": '{"service_query": "human_required"}'})).json()
    await client.post(f"/v1/agents/configs/{cfg['id']}/simulate", headers=_auth(sub))
    await client.post(f"/v1/agents/configs/{cfg['id']}/publish", headers=_auth(sub))
    return {"sub": sub, "profile_id": prof["id"], "agent_id": prof["agent_id"]}


async def _matter_with_jurisdiction(client, user, *, jurisdiction="lagos", facts=None) -> str:
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": jurisdiction})).json()
    for k, v in (facts or {}).items():
        await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(user),
                          json={"key": k, "value": v, "origin": "user_assertion"})
    return inq["id"]


async def test_my_agent_provisions_personal_agent(client):
    sub = "u_" + uuid.uuid4().hex
    r = await client.get("/v1/my-agent", headers=_auth(sub))
    assert r.status_code == 200
    assert r.json()["agent_type"] == "personal"
    # Idempotent: a second call returns the same agent.
    r2 = await client.get("/v1/my-agent", headers=_auth(sub))
    assert r2.json()["agent_id"] == r.json()["agent_id"]


async def test_concurrent_first_login_provisions_one_personal_agent(client):
    sub = "u_" + uuid.uuid4().hex
    responses = await asyncio.gather(*(
        client.get("/v1/my-agent", headers=_auth(sub)) for _ in range(8)
    ))
    assert all(r.status_code == 200 for r in responses)
    assert len({r.json()["agent_id"] for r in responses}) == 1
    # A later visit must still resolve an unambiguous persistent identity.
    later = await client.get("/v1/my-agent", headers=_auth(sub))
    assert later.status_code == 200
    assert later.json()["agent_id"] == responses[0].json()["agent_id"]


async def test_preview_requires_owned_agent(client):
    owner = "u_" + uuid.uuid4().hex
    attacker = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    # Attacker cannot preview a disclosure for someone else's agent.
    r = await client.post("/v1/mandates/preview", headers=_auth(attacker), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "x",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"]})
    assert r.status_code == 404


async def test_preview_then_grant_matching_hash(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner, facts={"topic": "contract"})
    preview = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "compare",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"],
        "requested_fact_keys": ["topic"]})).json()
    # The preview shows exactly what will be shared, with real recipient + owner.
    assert preview["jurisdiction"] == "lagos"
    assert preview["recipients"][0]["agent_id"] == firm["agent_id"]
    assert preview["recipients"][0]["verified"] is True
    assert preview["recipients"][0]["owner_display_name"]
    assert preview["shared_facts"] == [
        {"key": "topic", "value": "contract", "confirmation_state": "confirmed"}]
    # Grant with the matching hash succeeds; scope equals the preview exactly.
    ok = await client.post("/v1/mandates", headers=_auth(owner), json={
        "preview_hash": preview["preview_hash"]})
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["state"] == "active"
    assert body["allowed_recipient_agent_ids"] == [firm["agent_id"]]
    assert body["shareable_fact_keys"] == ["topic"]


async def test_grant_refused_when_fact_corrected_after_preview(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(owner), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    fact = (await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(owner),
                              json={"key": "amount", "value": "500000",
                                    "origin": "user_assertion"})).json()
    preview = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": inq["id"], "goal": "g",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"],
        "requested_fact_keys": ["amount"]})).json()
    # The user corrects the amount AFTER previewing. The grant must refuse.
    await client.patch(f"/v1/facts/{fact['id']}", headers={**_auth(owner), "If-Match": "1"},
                       json={"new_value": "900000"})
    r = await client.post("/v1/mandates", headers=_auth(owner), json={
        "preview_hash": preview["preview_hash"]})
    assert r.status_code == 409, r.text


async def test_preview_refuses_unconfirmed_fact(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    # No such confirmed fact: the preview refuses to put it in the package.
    r = await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "g",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"],
        "requested_fact_keys": ["secret_unconfirmed"]})
    assert r.status_code == 422


async def test_preview_refuses_unverified_recipient(client):
    owner = "u_" + uuid.uuid4().hex
    # A personal agent is not a verified professional recipient.
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    r = await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "g",
        "question": "Do you handle this?",
        "recipient_agent_ids": [agent_id], "message_types": ["service_query"]})
    assert r.status_code == 422


async def test_preview_refuses_matter_without_jurisdiction(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(owner),
                             json={"topic": "contract"})).json()  # no jurisdiction
    r = await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": inq["id"], "goal": "g",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"]})
    assert r.status_code == 422


async def test_task_lifecycle_and_cancel(client):
    sub = "u_" + uuid.uuid4().hex
    agent_id = (await client.get("/v1/my-agent", headers=_auth(sub))).json()["agent_id"]
    created = await client.post("/v1/agent-tasks", headers=_auth(sub), json={
        "agent_id": agent_id, "goal": "collect options", "max_messages": 4,
    })
    assert created.status_code == 201
    task_id = created.json()["id"]
    assert created.json()["state"] == "queued"
    got = await client.get(f"/v1/agent-tasks/{task_id}", headers=_auth(sub))
    assert got.status_code == 200
    cancelled = await client.post(f"/v1/agent-tasks/{task_id}/cancel", headers=_auth(sub))
    assert cancelled.status_code == 200
    assert cancelled.json()["cancel_requested"] is True


async def test_other_user_cannot_see_task(client):
    owner = "u_" + uuid.uuid4().hex
    attacker = "u_" + uuid.uuid4().hex
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    task_id = (await client.post("/v1/agent-tasks", headers=_auth(owner), json={
        "agent_id": agent_id, "goal": "private",
    })).json()["id"]
    r = await client.get(f"/v1/agent-tasks/{task_id}", headers=_auth(attacker))
    assert r.status_code == 404


async def test_revoke_mandate(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    preview = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "g",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"]})).json()
    mandate_id = (await client.post("/v1/mandates", headers=_auth(owner), json={
        "preview_hash": preview["preview_hash"]})).json()["id"]
    r = await client.post(f"/v1/mandates/{mandate_id}/revoke", headers=_auth(owner))
    assert r.status_code == 200
    assert r.json()["state"] == "revoked"
