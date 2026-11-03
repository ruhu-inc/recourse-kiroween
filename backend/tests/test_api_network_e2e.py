"""End to end over HTTP, using ONLY the endpoints the real UI uses.

Professionals are provisioned exactly as the console does: create a profile
(which provisions a lawyer agent), submit evidence, an operator verifies,
draft and publish a configuration. The user discovers them through the
registry, grants a mandate over a real matter, and sends requests that the
published agents handle. This is the path the semantic review found untested.
"""
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db import session as db_session
from app.llm.factory import get_provider
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.workers import processor
from tests.conftest import TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth

pytestmark = requires_pg
OPERATOR = "operator_e2e"




@pytest_asyncio.fixture
async def client(session, monkeypatch):
    monkeypatch.setenv("OPERATOR_SUBJECTS", OPERATOR)
    # Automatic release requires the activation flag (default OFF). The e2e path
    # exercises a real published, flag-on, in-scope automatic answer.
    monkeypatch.setenv("AUTONOMOUS_RELEASE_ENABLED", "true")
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _override():
        async with maker() as s:
            yield s

    app = create_app()
    app.dependency_overrides[db_session.get_session] = _override
    app.dependency_overrides[get_provider] = lambda: MockProvider()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.maker = maker  # type: ignore[attr-defined]  # lets tests run the worker
        yield c
    await engine.dispose()
    get_settings.cache_clear()


async def _console_publish(client, name: str, modes: str) -> dict:
    sub = "lawyer_" + uuid.uuid4().hex
    prof = (await client.post("/v1/profiles", headers=_auth(sub), json={
        "display_name": name, "jurisdictions": ["lagos"], "practice_areas": ["contract"],
        "languages": ["en"]})).json()
    assert prof["agent_type"] == "lawyer"  # never a personal agent
    ev = (await client.post(f"/v1/profiles/{prof['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR),
                      json={"approve": True, "expires_at": "2099-01-01"})
    cfg = (await client.post(f"/v1/agents/{prof['id']}/versions", headers=_auth(sub), json={
        "display_name": name, "allowed_jurisdictions": ["lagos"], "practice_areas": ["contract"],
        "approved_services": "Contract review", "action_modes": modes})).json()
    # The console runs an action-free simulation to produce coverage evidence for
    # the exact configuration before publishing (docs/11 section 5).
    sim = await client.post(f"/v1/agents/configs/{cfg['id']}/simulate", headers=_auth(sub))
    assert sim.status_code == 200, sim.text
    assert sim.json()["result"] == "passed", sim.text
    pub = await client.post(f"/v1/agents/configs/{cfg['id']}/publish", headers=_auth(sub))
    assert pub.status_code == 200, pub.text
    return {"sub": sub, "agent_id": prof["agent_id"]}


async def test_console_published_agents_complete_the_exchange(client):
    firm_a = await _console_publish(client, "Firm A", '{"service_query": "automatic"}')
    firm_b = await _console_publish(client, "Firm B", '{"service_query": "human_required"}')

    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    registry = (await client.get("/v1/agent-registry", headers=_auth(user))).json()["agents"]
    ids = {a["agent_id"] for a in registry}
    assert {firm_a["agent_id"], firm_b["agent_id"]} <= ids

    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    for k, v in {"topic": "contract", "jurisdiction": "lagos", "amount": "500000"}.items():
        await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(user),
                          json={"key": k, "value": v, "origin": "user_assertion"})
    mandate = (await client.post("/v1/mandates", headers=_auth(user), json={
        "grantee_agent_id": me, "goal": "compare", "matter_id": inq["id"],
        "allowed_recipient_agent_ids": [firm_a["agent_id"], firm_b["agent_id"]],
        "allowed_message_types": ["service_query"],
        "shareable_fact_keys": ["topic", "jurisdiction"]})).json()["id"]

    outcomes = {}
    for firm in (firm_a, firm_b):
        thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
            "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
            "matter_id": inq["id"]})).json()["thread_id"]
        r = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                              headers=_auth(user), json={
            "thread_id": thread, "client_message_id": "q1",
            "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
            "purpose": "service query",
            "payload": '{"question": "Do you handle contract reviews?", "category": "contract"}',
            "mandate_id": mandate, "disclosed_fact_keys": ["topic", "jurisdiction"]})
        assert r.status_code == 202, r.text
        assert r.json()["state"] == "queued"
        outcomes[firm["agent_id"]] = r.json()["job_id"]

    # The durable worker processes the queued jobs (not the HTTP request).
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    status = {}
    for agent_id, job_id in outcomes.items():
        status[agent_id] = (await client.get(f"/v1/agent-network/jobs/{job_id}",
                                             headers=_auth(user))).json()
    assert status[firm_a["agent_id"]]["outcome"] == "answered"
    assert status[firm_a["agent_id"]]["reply_message_id"]
    assert status[firm_b["agent_id"]]["outcome"] == "review_opened"

    # Firm B's lawyer sees and approves the bound review through the console API.
    inbox = (await client.get("/v1/reviews/inbox", headers=_auth(firm_b["sub"]))).json()
    assert len(inbox["reviews"]) == 1
    review = inbox["reviews"][0]
    ok = await client.post(f"/v1/reviews/{review['review_id']}/approve",
                           headers=_auth(firm_b["sub"]),
                           json={"approved_content": review["draft_content"]})
    assert ok.status_code == 200, ok.text

    # Unrelated lawyer sees nothing.
    other = (await client.get("/v1/reviews/inbox", headers=_auth(firm_a["sub"]))).json()
    assert other["reviews"] == []


async def test_out_of_mandate_disclosure_refused_over_http(client):
    firm = await _console_publish(client, "Firm C", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={"topic": "t"})).json()
    mandate = (await client.post("/v1/mandates", headers=_auth(user), json={
        "grantee_agent_id": me, "goal": "g", "matter_id": inq["id"],
        "allowed_recipient_agent_ids": [firm["agent_id"]],
        "allowed_message_types": ["service_query"], "shareable_fact_keys": ["topic"]})).json()
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"]})).json()["thread_id"]
    r = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                          headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "leak",
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "x", "mandate_id": mandate["id"], "disclosed_fact_keys": ["amount"]})
    assert r.status_code == 403
