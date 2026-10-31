"""HTTP tests for network + durable-task endpoints (R10, R12, R13, R22).

Owner-scoped authority throughout; cancellation is owner control authority.
"""
import uuid

import jwt
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.db import session as db_session
from app.main import create_app
from tests.conftest import TEST_DB_URL, requires_pg

pytestmark = requires_pg


def _dev_token(sub: str) -> str:
    return jwt.encode({"sub": sub}, "dev-secret-key-for-local-tests-only-32b", algorithm="HS256")


def _auth(sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {_dev_token(sub)}"}


@pytest_asyncio.fixture
async def client(session):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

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


async def test_my_agent_provisions_personal_agent(client):
    sub = "u_" + uuid.uuid4().hex
    r = await client.get("/v1/my-agent", headers=_auth(sub))
    assert r.status_code == 200
    assert r.json()["agent_type"] == "personal"
    # Idempotent: a second call returns the same agent.
    r2 = await client.get("/v1/my-agent", headers=_auth(sub))
    assert r2.json()["agent_id"] == r.json()["agent_id"]


async def test_grant_mandate_requires_owned_agent(client):
    owner = "u_" + uuid.uuid4().hex
    attacker = "u_" + uuid.uuid4().hex
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    # Attacker cannot grant a mandate for someone else's agent.
    r = await client.post("/v1/mandates", headers=_auth(attacker), json={
        "grantee_agent_id": agent_id, "goal": "x",
    })
    assert r.status_code == 404
    # Owner can.
    ok = await client.post("/v1/mandates", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "goal": "compare two firms",
        "allowed_message_types": ["service_query"], "shareable_fact_keys": ["topic"],
    })
    assert ok.status_code == 201
    assert ok.json()["state"] == "active"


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
    sub = "u_" + uuid.uuid4().hex
    agent_id = (await client.get("/v1/my-agent", headers=_auth(sub))).json()["agent_id"]
    mandate_id = (await client.post("/v1/mandates", headers=_auth(sub), json={
        "grantee_agent_id": agent_id, "goal": "g",
    })).json()["id"]
    r = await client.post(f"/v1/mandates/{mandate_id}/revoke", headers=_auth(sub))
    assert r.status_code == 200
    assert r.json()["state"] == "revoked"


async def test_demo_firms_seed_two_independent_agents(client):
    """R15: demo seeding creates two clearly-labelled independent firm agents."""
    sub = "u_" + uuid.uuid4().hex
    r = await client.post("/v1/demo/firms", headers=_auth(sub))
    assert r.status_code == 200, r.text
    firms = r.json()["firms"]
    assert len(firms) == 2
    # Distinct principals, both clearly demonstration-labelled.
    assert firms[0]["agent_id"] != firms[1]["agent_id"]
    assert all(f["verification_state"] == "demo_only" for f in firms)
    assert all("demonstration" in f["display_name"].lower() for f in firms)
    # Idempotent: a second call returns the same two agents.
    r2 = await client.post("/v1/demo/firms", headers=_auth(sub))
    ids1 = {f["agent_id"] for f in firms}
    ids2 = {f["agent_id"] for f in r2.json()["firms"]}
    assert ids1 == ids2


async def test_demo_firm_reply_service_info_and_review_gate(client):
    """Firm A -> automated-policy result; Firm B -> lawyer-review gate (R14)."""
    sub = "u_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(sub))).json()["agent_id"]
    firms = (await client.post("/v1/demo/firms", headers=_auth(sub))).json()["firms"]
    firm_a, firm_b = firms[0]["agent_id"], firms[1]["agent_id"]

    thread_a = (await client.post("/v1/agent-network/threads", headers=_auth(sub), json={
        "initiator_agent_id": me, "recipient_agent_id": firm_a})).json()["thread_id"]
    thread_b = (await client.post("/v1/agent-network/threads", headers=_auth(sub), json={
        "initiator_agent_id": me, "recipient_agent_id": firm_b})).json()["thread_id"]

    # Firm A: automated-under-policy service information.
    ra = await client.post("/v1/demo/firm-reply", headers=_auth(sub), json={
        "thread_id": thread_a, "firm_agent_id": firm_a, "client_message_id": "a_reply",
        "kind": "service_information", "purpose": "We handle this."})
    assert ra.status_code == 200
    assert ra.json()["message"]["provenance"] == "automated_policy"
    assert ra.json()["review_gate"] is None

    # Firm B: substantive -> lawyer-review gate pending.
    rb = await client.post("/v1/demo/firm-reply", headers=_auth(sub), json={
        "thread_id": thread_b, "firm_agent_id": firm_b, "client_message_id": "b_reply",
        "kind": "review_request", "purpose": "Strategy needs review",
        "substantive_content": "Detailed strategy advice."})
    assert rb.status_code == 200
    assert rb.json()["message"] is None
    assert rb.json()["review_gate"]["state"] == "pending"
    assert len(rb.json()["review_gate"]["content_hash"]) == 64
