"""End-to-end: drive the two-firm peer exchange over HTTP (R10, R13).

The personal side acts entirely through the authenticated API. Firm agents are
created via the setup service (they are org-owned, not user-provisioned) and the
personal agent sends authenticated, mandate-bounded messages to both over HTTP.
"""
import json
import uuid

import jwt
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import session as db_session
from app.llm.factory import get_provider
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.models.identity import AgentIdentity, User
from app.models.professional import Verification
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
    app.dependency_overrides[get_provider] = lambda: MockProvider()
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    # Two independently-owned firm agents, each with a PUBLISHED configuration
    # (a firm must be published to receive and handle queries — the real path).
    async def _published_firm(s, name, modes):
        lawyer = User(auth_subject="auth_" + name + "_" + __import__("uuid").uuid4().hex,
                      display_name=name)
        s.add(lawyer)
        await s.flush()
        fa = AgentIdentity(agent_type="firm", owner_user_id=lawyer.id, display_name=name)
        s.add(fa)
        await s.flush()
        profile = await prof.create_profile(s, owner_user_id=lawyer.id, display_name=name,
                                            jurisdictions=["configured_jurisdiction"],
                                            practice_areas=["services_contract"], languages=["en"])
        s.add(Verification(profile_id=profile.id, check_type="bar", reviewer="ops",
                           state="verified"))
        await s.commit()
        cfg = await prof.draft_configuration(
            s, profile_id=profile.id, owner_user_id=lawyer.id, agent_id=fa.id,
            draft=prof.ConfigDraft(
                display_name=name,
                allowed_jurisdictions=["configured_jurisdiction"],
                practice_areas=["services_contract"],
                approved_services="Contract review",
                action_modes=json.dumps(modes),
            ))
        await prof.publish_configuration(s, config_id=cfg.id, owner_user_id=lawyer.id)
        return fa

    class _Wrap:
        def __init__(self, agent):
            self.agent = agent

    async with maker() as s:
        fa = await _published_firm(s, "Firm A", {"service_query": "automatic"})
        fb = await _published_firm(s, "Firm B", {"service_query": "automatic"})
        firm_a, firm_b = _Wrap(fa), _Wrap(fb)
    async with client:
        yield client, firm_a, firm_b
    await engine.dispose()


async def test_two_firm_exchange_over_http(ctx):
    client, firm_a, firm_b = ctx
    sub = "u_" + uuid.uuid4().hex

    # Personal agent via API.
    me = (await client.get("/v1/my-agent", headers=_auth(sub))).json()["agent_id"]

    # A matter with confirmed facts, then a bounded mandate over it.
    inq = (await client.post("/v1/inquiries", headers=_auth(sub), json={
        "topic": "services_contract", "jurisdiction": "configured_jurisdiction"})).json()
    for k, v in {"topic": "services_contract", "jurisdiction": "configured_jurisdiction",
                 "amount": "500000"}.items():
        await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(sub),
                          json={"key": k, "value": v, "origin": "user_assertion"})
    mandate = (await client.post("/v1/mandates", headers=_auth(sub), json={
        "grantee_agent_id": me, "goal": "compare two firms", "matter_id": inq["id"],
        "allowed_recipient_agent_ids": [firm_a.agent.id, firm_b.agent.id],
        "allowed_message_types": ["service_query"],
        "shareable_fact_keys": ["topic", "jurisdiction"],
    })).json()["id"]

    # Open a thread to each firm.
    thread_a = (await client.post("/v1/agent-network/threads", headers=_auth(sub), json={
        "initiator_agent_id": me, "recipient_agent_id": firm_a.agent.id,
    })).json()["thread_id"]
    thread_b = (await client.post("/v1/agent-network/threads", headers=_auth(sub), json={
        "initiator_agent_id": me, "recipient_agent_id": firm_b.agent.id,
    })).json()["thread_id"]

    # Send an authenticated, mandate-bounded service query to each firm over HTTP.
    for thread, firm, cid in [(thread_a, firm_a, "q_a"), (thread_b, firm_b, "q_b")]:
        r = await client.post(
            f"/v1/agent-network/messages?acting_agent_id={me}", headers=_auth(sub),
            json={"thread_id": thread, "client_message_id": cid,
                  "recipient_agent_id": firm.agent.id, "message_type": "service_query",
                  "purpose": "Do you handle this?", "mandate_id": mandate,
                  "disclosed_fact_keys": ["topic", "jurisdiction"]},
        )
        assert r.status_code == 201, r.text
        # Automatic mode -> the firm agent answered under policy.
        assert r.json()["outcome"] == "answered"
        assert r.json()["provenance"] == "automated_under_policy"

    # Duplicate send (same thread + client_message_id) is deduplicated over HTTP.
    dup = await client.post(
        f"/v1/agent-network/messages?acting_agent_id={me}", headers=_auth(sub),
        json={"thread_id": thread_a, "client_message_id": "q_a",
              "recipient_agent_id": firm_a.agent.id, "message_type": "service_query",
              "purpose": "Do you handle this?", "mandate_id": mandate,
              "disclosed_fact_keys": ["topic", "jurisdiction"]},
    )
    assert dup.status_code == 201
    # Same client_message_id with different disclosure is a conflict, not a resend.
    changed = await client.post(
        f"/v1/agent-network/messages?acting_agent_id={me}", headers=_auth(sub),
        json={"thread_id": thread_a, "client_message_id": "q_a",
              "recipient_agent_id": firm_a.agent.id, "message_type": "service_query",
              "purpose": "Do you handle this?", "mandate_id": mandate,
              "disclosed_fact_keys": ["topic"]},
    )
    assert changed.status_code == 409
    view_a = (await client.get(f"/v1/agent-network/threads/{thread_a}", headers=_auth(sub))).json()
    assert len([m for m in view_a["messages"] if m["client_message_id"] == "q_a"]) == 1

    # A disclosure outside the mandate (amount) is refused with 403 over HTTP.
    bad = await client.post(
        f"/v1/agent-network/messages?acting_agent_id={me}", headers=_auth(sub),
        json={"thread_id": thread_a, "client_message_id": "leak",
              "recipient_agent_id": firm_a.agent.id, "message_type": "service_query",
              "purpose": "x", "mandate_id": mandate,
              "disclosed_fact_keys": ["topic", "amount"]},
    )
    assert bad.status_code == 403
    assert bad.json()["code"] == "mandate_violation"

    # Isolation: the personal agent sees each thread; the two firms are separate.
    view_b = (await client.get(f"/v1/agent-network/threads/{thread_b}", headers=_auth(sub))).json()
    a_parts = set(view_a["participants"])
    b_parts = set(view_b["participants"])
    assert firm_b.agent.id not in a_parts
    assert firm_a.agent.id not in b_parts
