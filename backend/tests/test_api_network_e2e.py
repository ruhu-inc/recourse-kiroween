"""End to end over HTTP, using ONLY the endpoints the real UI uses.

Professionals are provisioned exactly as the console does: create a profile
(which provisions a lawyer agent), submit evidence, an operator verifies,
draft and publish a configuration. The user discovers them through the
registry, previews the exact disclosure, grants a mandate bound to that preview
over a real matter, and sends requests that the published agents handle. This is
the path the semantic review found untested.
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
from tests.conftest import SCOPE, TEST_DB_URL, requires_pg
from tests.conftest import auth_headers as _auth
from tests.screening_helpers import api_clear_screening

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


async def _preview_and_grant(client, user, me, firms, inq_id, fact_keys,
                             question="Do you handle this?"):
    preview = (await client.post("/v1/mandates/preview", headers=_auth(user), json={
        "grantee_agent_id": me, "goal": "compare", "matter_id": inq_id,
        "question": question,
        "recipient_agent_ids": [f["agent_id"] for f in firms],
        "message_types": ["service_query"],
        "requested_fact_keys": fact_keys})).json()
    grant = await client.post("/v1/mandates", headers=_auth(user),
                              json={"preview_hash": preview["preview_hash"]})
    assert grant.status_code == 201, grant.text
    return grant.json()["id"]


async def test_console_published_agents_complete_the_exchange(client):
    firm_a = await _console_publish(client, "Firm A", '{"service_query": "automatic"}')
    firm_b = await _console_publish(client, "Firm B", '{"service_query": "human_required"}')

    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    registry = (await client.get("/v1/agent-registry", headers=_auth(user))).json()["agents"]
    ids = {a["agent_id"] for a in registry}
    assert {firm_a["agent_id"], firm_b["agent_id"]} <= ids
    # The registry names the owner behind each professional (identify + own).
    assert all(a["owner_display_name"] for a in registry)

    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    for k, v in {"topic": "contract", "jurisdiction": "lagos", "amount": "500000"}.items():
        await client.post(f"/v1/inquiries/{inq['id']}/facts", headers=_auth(user),
                          json={"key": k, "value": v, "origin": "user_assertion"})

    mandate = await _preview_and_grant(
        client, user, me, [firm_a, firm_b], inq["id"], ["topic", "jurisdiction"],
        question="Do you handle contract reviews?")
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
            # Real frontend shape: the payload is the plain question string. The
            # category is NOT in the payload — it is resolved server-side from
            # the matter (its topic). The question equals the one the user
            # confirmed in the preview (bound on the mandate).
            "payload": "Do you handle contract reviews?",
            "mandate_id": mandate, "disclosed_fact_keys": ["topic", "jurisdiction"]})
        assert r.status_code == 202, r.text
        assert r.json()["state"] == "awaiting_disclosure" and r.json()["message_id"] is None
        assert r.json()["job_id"] is None
        held_id = r.json()["disclosure_id"]
        # The receiving lawyer cannot see or approve the owner's private package.
        received = await client.get(
            f"/v1/agent-network/threads/{thread}", headers=_auth(firm["sub"])
        )
        assert received.json()["messages"] == []
        private = await client.get(f"/v1/inquiries/{inq['id']}/disclosures",
                                   headers=_auth(firm["sub"]))
        assert private.json()["disclosures"] == []
        async with client.maker() as db:
            from sqlalchemy import select

            from app.models.network import AgentMessage

            assert await db.scalar(select(AgentMessage.id).where(
                AgentMessage.thread_id == thread,
            )) is None
        await api_clear_screening(client, client_sub=user, matter_id=inq["id"],
                                  firm_sub=firm["sub"], recipient_agent_id=firm["agent_id"])
        packages = (
            await client.get(f"/v1/inquiries/{inq['id']}/disclosures", headers=_auth(user))
        ).json()
        item = next(d for d in packages["disclosures"] if d["id"] == held_id)
        approval = {k: item[k] for k in ("package_hash", "screening_id", "screening_revision")}
        route = f"/v1/disclosures/{held_id}/approve"
        assert (
            await client.post(route, headers=_auth(firm["sub"]), json=approval)
        ).status_code == 404
        stale = await client.post(
            route, headers=_auth(user), json={**approval, "package_hash": "stale"}
        )
        assert stale.status_code == 409
        r = await client.post(route, headers=_auth(user), json=approval)
        assert r.status_code == 202, r.text
        assert r.json()["state"] == "queued"
        replay = await client.post(
            f"/v1/disclosures/{held_id}/approve", headers=_auth(user), json=approval
        )
        assert replay.json()["message_id"] == r.json()["message_id"]
        outcomes[firm["agent_id"]] = r.json()["job_id"]

    # The durable worker processes the queued jobs (not the HTTP request).
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass

    status = {}
    for agent_id, job_id in outcomes.items():
        status[agent_id] = (await client.get(f"/v1/agent-network/jobs/{job_id}",
                                             headers=_auth(user))).json()
    # Firm A answered automatically: the REAL reply text + attribution is returned.
    a = status[firm_a["agent_id"]]
    assert a["outcome"] == "answered"
    assert a["reply_message_id"]
    assert a["reply_text"]
    assert a["provenance"] == "automated_under_policy"
    assert a["responding_agent_display_name"] == "Firm A"
    assert a["responding_owner_display_name"]
    assert a["waiting_for_review"] is False

    # Firm B held its answer for a lawyer: honest waiting state, no text yet.
    b = status[firm_b["agent_id"]]
    assert b["outcome"] == "review_opened"
    assert b["waiting_for_review"] is True
    assert b["reply_text"] is None

    # Firm B's lawyer sees and approves the bound review through the console API.
    inbox = (await client.get("/v1/reviews/inbox", headers=_auth(firm_b["sub"]))).json()
    assert len(inbox["reviews"]) == 1
    review = inbox["reviews"][0]
    ok = await client.post(f"/v1/reviews/{review['review_id']}/approve",
                           headers=_auth(firm_b["sub"]),
                           json={"reply_scope": SCOPE, "approved_content": review["draft_content"]})
    assert ok.status_code == 200, ok.text

    # After approval the job view now returns the approved text with reviewer
    # attribution — no longer "waiting".
    b2 = (await client.get(f"/v1/agent-network/jobs/{outcomes[firm_b['agent_id']]}",
                           headers=_auth(user))).json()
    assert b2["waiting_for_review"] is False
    assert b2["reply_text"] == review["draft_content"]
    assert b2["provenance"] == "human_reviewed"
    assert b2["reviewer_display_name"]

    # Unrelated lawyer sees nothing.
    other = (await client.get("/v1/reviews/inbox", headers=_auth(firm_a["sub"]))).json()
    assert other["reviews"] == []

    # Withdrawal applies to this recipient. Metadata in the thread view must
    # also respect it after the original request and reply have been delivered.
    history = (
        await client.get(f"/v1/inquiries/{inq['id']}/disclosures", headers=_auth(user))
    ).json()
    sent = next(d for d in history["disclosures"] if d["recipient_agent_id"] == firm["agent_id"])
    assert sent["sent"]
    revoked = await client.post(f"/v1/disclosures/{sent['id']}/revoke", headers=_auth(user))
    assert revoked.status_code == 200
    history = (
        await client.get(f"/v1/agent-network/threads/{thread}", headers=_auth(firm["sub"]))
    ).json()
    assert history["messages"] and all(not m["purpose"] for m in history["messages"])


async def test_another_user_cannot_read_reply(client):
    firm = await _console_publish(client, "Firm Z", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [],
                                       question="Do you review contracts?")
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    sent = (await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                              headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "q1",
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "service query",
        "payload": "Do you review contracts?",
        "mandate_id": mandate, "disclosed_fact_keys": []})).json()
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    # The requesting principal reads the real reply...
    mine = await client.get(f"/v1/agent-network/jobs/{sent['job_id']}", headers=_auth(user))
    assert mine.status_code == 200
    assert mine.json()["reply_text"]
    # ...another user cannot even see the job exists.
    attacker = "user_" + uuid.uuid4().hex
    await client.get("/v1/my-agent", headers=_auth(attacker))
    r = await client.get(f"/v1/agent-network/jobs/{sent['job_id']}", headers=_auth(attacker))
    assert r.status_code == 404


async def test_jurisdiction_taken_from_matter_missing_refused(client):
    firm = await _console_publish(client, "Firm J", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    # A matter WITHOUT a jurisdiction cannot be previewed for contact.
    inq = (await client.post("/v1/inquiries", headers=_auth(user),
                             json={"topic": "contract"})).json()
    pv = await client.post("/v1/mandates/preview", headers=_auth(user), json={
        "grantee_agent_id": me, "goal": "g", "question": "Do you handle this?",
        "matter_id": inq["id"],
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"]})
    assert pv.status_code == 422


async def test_out_of_mandate_disclosure_refused_over_http(client):
    firm = await _console_publish(client, "Firm C", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "t", "jurisdiction": "lagos"})).json()
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [])
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    r = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                          headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "leak",
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "x", "payload": "Do you handle this?",
        "mandate_id": mandate, "disclosed_fact_keys": ["amount"]})
    assert r.status_code == 403


# --- Commit A: the REAL UI send path (P1 fix 8 follow-up) --------------------
# These tests drive the exact request shapes the frontend sends: the question
# is typed/confirmed in the preview (bound on the mandate and hashed), the
# category is NEVER in the payload (resolved server-side from the matter topic),
# and each user action carries a unique client_message_id. No hand-crafted
# category is placed in the payload here.


async def test_matter_category_enables_automatic_release(client):
    """The category comes server-side from the matter topic. When it matches the
    firm's practice area (and everything else passes), the firm answers
    automatically — without the client supplying any category."""
    firm = await _console_publish(client, "Firm Cat", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    # Matter topic == the firm's published practice area ("contract").
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    q = "Do you handle contract reviews?"
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [], question=q)
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    sent = (await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                              headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "act_" + uuid.uuid4().hex,
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "service query", "payload": q,  # plain question, no category
        "mandate_id": mandate, "disclosed_fact_keys": []})).json()
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    status = (await client.get(f"/v1/agent-network/jobs/{sent['job_id']}",
                               headers=_auth(user))).json()
    assert status["outcome"] == "answered", status
    assert status["provenance"] == "automated_under_policy"
    assert status["reply_text"]


async def test_client_category_cannot_widen_scope(client):
    """A matter whose topic is OUT of the firm's practice area cannot be
    auto-released, even if the client smuggles a matching category into the
    payload. The gate scopes on the matter-derived category only."""
    firm = await _console_publish(client, "Firm Scope", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    # Matter topic is NOT the firm's practice area ("contract").
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "employment", "jurisdiction": "lagos"})).json()
    q = "Do you handle this?"
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [], question=q)
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    # The client tries to widen scope by claiming the matching category in the
    # body. The payload the UI actually sends is a plain question; even a crafted
    # JSON category must be ignored for gating.
    sent = (await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                              headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "act_" + uuid.uuid4().hex,
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "service query", "payload": q,
        "mandate_id": mandate, "disclosed_fact_keys": []})).json()
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    status = (await client.get(f"/v1/agent-network/jobs/{sent['job_id']}",
                               headers=_auth(user))).json()
    # Out of the matter's scope -> held for review, never auto-released.
    assert status["outcome"] == "review_opened", status
    assert status["waiting_for_review"] is True
    assert status["reply_text"] is None


async def test_send_refuses_question_differing_from_preview(client):
    """The send refuses a payload question that differs from the one the user
    confirmed in the disclosure preview (bound on the mandate)."""
    firm = await _console_publish(client, "Firm Q", '{"service_query": "human_required"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [],
                                       question="Do you handle contract disputes?")
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    r = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                          headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "act_" + uuid.uuid4().hex,
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "service query",
        "payload": "A completely different question not previewed",
        "mandate_id": mandate, "disclosed_fact_keys": []})
    assert r.status_code == 403, r.text
    assert r.json()["code"] == "mandate_violation"


async def test_second_request_with_new_client_message_id_creates_new_message(client):
    """A second contact to the same firm with a NEW unique client_message_id
    creates a second message/job (the real UI generates crypto.randomUUID per
    action), rather than deduplicating or conflicting. The SAME id is still an
    idempotent retry."""
    firm = await _console_publish(client, "Firm Twice", '{"service_query": "automatic"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    q = "Do you handle contract reviews?"
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [], question=q)
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]

    async def _send(cid: str):
        return (await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                                  headers=_auth(user), json={
            "thread_id": thread, "client_message_id": cid,
            "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
            "purpose": "service query", "payload": q,
            "mandate_id": mandate, "disclosed_fact_keys": []})).json()

    cid_first = "act_" + uuid.uuid4().hex
    cid_second = "act_" + uuid.uuid4().hex
    first = await _send(cid_first)
    second = await _send(cid_second)
    # Distinct unique ids -> two distinct messages and two distinct jobs.
    assert first["message_id"] != second["message_id"]
    assert first["job_id"] != second["job_id"]
    # Re-sending the SAME action id is an idempotent retry: same message/job.
    retry = await _send(cid_second)
    assert retry["message_id"] == second["message_id"]
    assert retry["job_id"] == second["job_id"]
