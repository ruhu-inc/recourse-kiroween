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
    """Provision a verified, published professional agent through the governed builder.
    Returns {sub, profile_id, agent_id}."""
    from tests.conftest import governed_publish_http

    sub = "lawyer_" + uuid.uuid4().hex
    prof = (await client.post("/v1/profiles", headers=_auth(sub), json={
        "display_name": name, "jurisdictions": list(jurisdictions),
        "practice_areas": ["contract"], "languages": ["en"]})).json()
    ev = (await client.post(f"/v1/profiles/{prof['id']}/verification", headers=_auth(sub),
                            json={"check_type": "bar"})).json()
    await client.post(f"/v1/verifications/{ev['id']}/decide", headers=_auth(OPERATOR),
                      json={"approve": True, "expires_at": "2099-01-01"})
    await governed_publish_http(
        client,
        headers=_auth(sub),
        profile_id=prof["id"],
        services="Contract review",
        service_mode="human_required",
        review_mode="human_required",
    )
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


async def test_agent_appearance_is_chosen_per_person_and_validated(client):
    owner = "u_" + uuid.uuid4().hex
    other = "u_" + uuid.uuid4().hex
    first = (await client.get("/v1/my-agent", headers=_auth(owner))).json()
    assert first["appearance"] is None  # default look until chosen

    # A look without a shape (as older apps send it) is round.
    chosen = await client.put(
        "/v1/my-agent/appearance", json={"style": "owl", "color": "violet"}, headers=_auth(owner))
    assert chosen.status_code == 200
    assert chosen.json()["appearance"] == {"style": "owl", "color": "violet", "shape": "pebble"}
    shaped = await client.put(
        "/v1/my-agent/appearance", json={"style": "owl", "color": "violet", "shape": "cloud"},
        headers=_auth(owner))
    assert shaped.json()["appearance"] == {"style": "owl", "color": "violet", "shape": "cloud"}
    again = (await client.get("/v1/my-agent", headers=_auth(owner))).json()
    assert again["appearance"] == {"style": "owl", "color": "violet", "shape": "cloud"}
    assert again["agent_id"] == first["agent_id"]

    # Only the listed looks are accepted, and one person's choice is theirs alone.
    for bad in ({"style": "robot", "color": "violet"}, {"style": "owl", "color": "#ff0000"},
                {"style": "owl"}, {"style": "owl", "color": "violet", "shape": "ghost"}):
        r = await client.put("/v1/my-agent/appearance", json=bad, headers=_auth(owner))
        assert r.status_code == 422
    assert (await client.get("/v1/my-agent", headers=_auth(other))).json()["appearance"] is None


async def test_people_can_name_their_agent(client):
    owner = "u_" + uuid.uuid4().hex
    other = "u_" + uuid.uuid4().hex
    first = (await client.get("/v1/my-agent", headers=_auth(owner))).json()
    assert first["display_name"] == "Personal agent"  # the apps say "your agent"

    named = await client.put("/v1/my-agent/name", json={"display_name": "  Ada\u202e \n Lovelace "},
                             headers=_auth(owner))
    assert named.status_code == 200
    assert named.json()["display_name"] == "Ada Lovelace"  # one tidy line
    mine = (await client.get("/v1/my-agent", headers=_auth(owner))).json()
    theirs = (await client.get("/v1/my-agent", headers=_auth(other))).json()
    assert mine["display_name"] == "Ada Lovelace"
    assert theirs["display_name"] == "Personal agent"

    too_long = await client.put("/v1/my-agent/name", json={"display_name": "x" * 41},
                                headers=_auth(owner))
    assert too_long.status_code == 422
    # An empty name goes back to the default.
    reset = await client.put("/v1/my-agent/name", json={"display_name": "   "},
                             headers=_auth(owner))
    assert reset.json()["display_name"] == "Personal agent"


async def test_renaming_a_chat_is_owner_only_and_leaves_the_topic_alone(client):
    owner = "u_" + uuid.uuid4().hex
    inq = (await client.post("/v1/inquiries", headers=_auth(owner), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    assert inq["title"] is None

    title_url = f"/v1/inquiries/{inq['id']}/title"
    renamed = await client.put(title_url, json={"title": " Deposit  dispute "},
                               headers=_auth(owner))
    assert renamed.status_code == 200
    body = renamed.json()
    assert body["title"] == "Deposit dispute"
    # The topic travels with requests to lawyers, so a rename never changes it,
    # nor the revision that previews and consent are bound to.
    assert body["topic"] == "contract" and body["revision"] == inq["revision"]
    listed = (await client.get("/v1/inquiries", headers=_auth(owner))).json()["matters"]
    assert [m["title"] for m in listed if m["id"] == inq["id"]] == ["Deposit dispute"]

    stranger = "u_" + uuid.uuid4().hex
    r = await client.put(title_url, json={"title": "Mine"}, headers=_auth(stranger))
    assert r.status_code == 404
    too_long = await client.put(title_url, json={"title": "x" * 121}, headers=_auth(owner))
    assert too_long.status_code == 422
    cleared = await client.put(title_url, json={"title": ""}, headers=_auth(owner))
    assert cleared.json()["title"] is None


async def test_guest_availability_needs_no_token(client):
    r = await client.get("/v1/guest/availability")
    assert r.status_code == 200
    assert r.json() == {"available": False}  # guest chat is off unless configured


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


async def test_task_pause_resume_and_cancel_are_owner_scoped(client):
    sub = "u_" + uuid.uuid4().hex
    agent = (await client.get("/v1/my-agent", headers=_auth(sub))).json()["agent_id"]
    created = await client.post("/v1/agent-tasks", headers=_auth(sub), json={
        "agent_id": agent, "goal": "Collect options"})
    task_id = created.json()["id"]
    for action in ("pause", "resume", "cancel"):
        denied = await client.post(f"/v1/agent-tasks/{task_id}/{action}", headers=_auth("stranger"))
        assert denied.status_code == 404
    paused = await client.post(f"/v1/agent-tasks/{task_id}/pause", headers=_auth(sub))
    assert paused.status_code == 200 and paused.json()["state"] == "paused"
    resumed = await client.post(f"/v1/agent-tasks/{task_id}/resume", headers=_auth(sub))
    assert resumed.status_code == 200 and resumed.json()["state"] == "queued"
    cancelled = await client.post(f"/v1/agent-tasks/{task_id}/cancel", headers=_auth(sub))
    assert cancelled.json()["state"] == "cancelled"
    assert (await client.post(f"/v1/agent-tasks/{task_id}/resume",
                              headers=_auth(sub))).status_code == 409


async def test_task_cannot_attach_another_users_matter_or_negative_budget(client):
    owner, attacker = "u_" + uuid.uuid4().hex, "u_" + uuid.uuid4().hex
    matter = await _matter_with_jurisdiction(client, owner)
    agent = (await client.get("/v1/my-agent", headers=_auth(attacker))).json()["agent_id"]
    denied = await client.post("/v1/agent-tasks", headers=_auth(attacker), json={
        "agent_id": agent, "matter_id": matter, "goal": "Unauthorized"})
    assert denied.status_code == 404
    bad_budget = await client.post("/v1/agent-tasks", headers=_auth(attacker), json={
        "agent_id": agent, "goal": "Invalid budget", "max_messages": -1})
    assert bad_budget.status_code == 422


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


async def test_outreach_without_task_id_has_durable_budget_and_child_controls(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    preview = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "Collect options",
        "question": "Do you handle this?", "max_messages": 1, "max_hop_depth": 2,
        "max_tokens": 5000, "max_cost_usd_nanos": 10000000,
        "max_model_calls": 5,
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"]})).json()
    mandate = (await client.post("/v1/mandates", headers=_auth(owner), json={
        "preview_hash": preview["preview_hash"]})).json()
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(owner), json={
        "initiator_agent_id": agent_id, "recipient_agent_id": firm["agent_id"],
        "matter_id": matter})).json()
    request = dict(thread_id=thread["thread_id"], client_message_id="first",
                   recipient_agent_id=firm["agent_id"], message_type="service_query",
                   purpose="Collect options", payload="Do you handle this?",
                   mandate_id=mandate["id"])
    url = f"/v1/agent-network/messages?acting_agent_id={agent_id}"
    accepted = await client.post(url, headers=_auth(owner), json=request)
    assert accepted.status_code == 202
    task_id = accepted.json()["task_id"]
    task = (await client.get(f"/v1/agent-tasks/{task_id}", headers=_auth(owner))).json()
    assert task["messages_used"] == task["max_messages"] == 1
    assert task["expires_at"] and task["max_hop_depth"] == 2
    assert preview["max_tokens"] == task["max_tokens"] == 5000
    assert preview["max_cost_usd_nanos"] == task["max_cost_usd_nanos"] == 10000000
    assert preview["max_model_calls"] == task["max_model_calls"] == 5
    assert preview["question"] == request["payload"]
    child_body = dict(agent_id=agent_id, matter_id=matter, parent_task_id=task_id,
                      goal="Scoped branch", max_messages=1, max_hop_depth=1,
                      recipient_agent_id=firm["agent_id"])
    created = await client.post("/v1/agent-tasks", headers=_auth(owner), json=child_body)
    assert created.status_code == 201 and created.json()["parent_task_id"] == task_id
    assert created.json()["max_model_calls"] == 5
    enlarged = await client.post("/v1/agent-tasks", headers=_auth(owner), json={
        **child_body, "max_model_calls": 6})
    assert enlarged.status_code == 409
    invalid = await client.post("/v1/agent-tasks", headers=_auth(owner), json={
        **child_body, "max_model_calls": True})
    assert invalid.status_code == 422
    child_id = created.json()["id"]
    replay = await client.post(url, headers=_auth(owner), json=request)
    assert replay.json()["message_id"] == accepted.json()["message_id"]
    overflow = await client.post(url, headers=_auth(owner), json={
        **request, "client_message_id": "second", "task_id": child_id})
    assert overflow.status_code == 409 and overflow.json()["code"] == "task_limit"
    for current_id in (task_id, child_id):
        stopped = (await client.get(f"/v1/agent-tasks/{current_id}", headers=_auth(owner))).json()
        assert stopped["state"] == "expired" and "message budget" in stopped["stop_reason"]


async def test_model_budgets_are_bound_to_the_exact_confirmed_preview(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    base = dict(grantee_agent_id=agent_id, matter_id=matter, goal="Collect options",
                question="Do you handle this?", recipient_agent_ids=[firm["agent_id"]],
                message_types=["service_query"], max_tokens=1000, max_cost_usd_nanos=50000)
    first = (await client.post("/v1/mandates/preview", headers=_auth(owner), json=base)).json()
    cost_changed = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        **base, "max_cost_usd_nanos": 60000})).json()
    tokens_changed = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        **base, "max_tokens": 2000})).json()
    calls_changed = (await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        **base, "max_model_calls": 2})).json()
    assert len({p["preview_hash"] for p in (
        first, cost_changed, tokens_changed, calls_changed)}) == 4


async def test_thread_cannot_be_opened_to_a_personal_agent_and_ids_are_not_probeable(client):
    user = "user_" + uuid.uuid4().hex
    other = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    theirs = (await client.get("/v1/my-agent", headers=_auth(other))).json()["agent_id"]
    personal = await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": theirs})
    unknown = await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": "does-not-exist"})
    assert personal.status_code == unknown.status_code == 404
    strip = {"correlation_id"}
    assert {k: v for k, v in personal.json().items() if k not in strip} == {
        k: v for k, v in unknown.json().items() if k not in strip}


async def test_professional_owner_cannot_post_replies_through_the_send_route(client):
    """A professional agent's reply needs review, human control or its published
    policy. The send route must not store its owner's text as a delivered reply."""
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client)
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(owner), json={
        "initiator_agent_id": agent_id, "recipient_agent_id": firm["agent_id"],
        "matter_id": matter})).json()
    url = f"/v1/agent-network/messages?acting_agent_id={firm['agent_id']}"
    for message_type in ("result", "task_update", "cancel"):
        refused = await client.post(url, headers=_auth(firm["sub"]), json={
            "thread_id": thread["thread_id"], "client_message_id": "forged_" + message_type,
            "recipient_agent_id": agent_id, "message_type": message_type,
            "purpose": "unreviewed advice", "payload": '{"text": "You should sue."}'})
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "professional_send_not_allowed"
    seen = await client.get(f"/v1/agent-network/threads/{thread['thread_id']}",
                            headers=_auth(owner))
    assert seen.status_code == 200 and seen.json()["messages"] == []


async def test_clients_see_the_profile_name_not_the_owner_account_id(client):
    """A first sign-in knows only the account id. The registry and the consent
    preview must name the professional, and never expose that id."""
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(client, name="Jane Doe Law")
    registry = await client.get("/v1/agent-registry", headers=_auth(owner))
    assert registry.status_code == 200 and firm["sub"] not in registry.text
    listed = next(a for a in registry.json()["agents"] if a["agent_id"] == firm["agent_id"])
    assert listed["owner_display_name"] == "Jane Doe Law"
    assert listed["agent_type"] in ("lawyer", "firm")
    agent_id = (await client.get("/v1/my-agent", headers=_auth(owner))).json()["agent_id"]
    matter = await _matter_with_jurisdiction(client, owner)
    preview = await client.post("/v1/mandates/preview", headers=_auth(owner), json={
        "grantee_agent_id": agent_id, "matter_id": matter, "goal": "compare",
        "question": "Do you handle this?",
        "recipient_agent_ids": [firm["agent_id"]], "message_types": ["service_query"]})
    assert preview.status_code == 200 and firm["sub"] not in preview.text
    assert preview.json()["recipients"][0]["owner_display_name"] == "Jane Doe Law"


@requires_pg
async def test_lawyer_matches_use_only_the_callers_own_matter(client):
    owner = "u_" + uuid.uuid4().hex
    firm = await _publish_professional(
        client, name="Lagos Contract Desk", jurisdictions=("lagos",))
    matter = await _matter_with_jurisdiction(client, owner, jurisdiction="lagos")
    found = await client.get(
        "/v1/lawyer-matches", params={"matter_id": matter}, headers=_auth(owner))
    assert found.status_code == 200
    body = found.json()
    assert body["matter_jurisdiction"] == "lagos" and "fallback" not in body
    listed = next(m for m in body["matches"] if m["agent_id"] == firm["agent_id"])
    assert "Acts in lagos" in listed["reasons"]
    other = "u_" + uuid.uuid4().hex
    hidden = await client.get(
        "/v1/lawyer-matches", params={"matter_id": matter}, headers=_auth(other))
    assert hidden.status_code == 404


@requires_pg
async def test_lawyer_matches_never_list_unmatched_agents(client):
    owner = "u_" + uuid.uuid4().hex
    await _publish_professional(client, name="Lagos Contract Desk", jurisdictions=("lagos",))
    # A search that matches nothing returns nothing, not everyone.
    none = (await client.get("/v1/lawyer-matches", params={"q": "zzzqqq"},
                             headers=_auth(owner))).json()
    assert none["matches"] == [] and "fallback" not in none
    # A matter in a place nobody acts in returns nothing.
    matter = (await client.post("/v1/inquiries", headers=_auth(owner), json={
        "topic": "zzzqqq", "jurisdiction": "narnia"})).json()["id"]
    away = (await client.get("/v1/lawyer-matches", params={"matter_id": matter},
                             headers=_auth(owner))).json()
    assert away["matches"] == []
    # An unknown handle returns nothing.
    handle = (await client.get("/v1/lawyer-matches", params={"q": "@no-such-desk"},
                               headers=_auth(owner))).json()
    assert handle["matches"] == []
    # With nothing to match on, everyone is listed (Requirement 2.8).
    everyone = (await client.get("/v1/lawyer-matches", headers=_auth(owner))).json()
    assert len(everyone["matches"]) >= 1


@requires_pg
async def test_account_role_is_recorded_per_person_and_grants_nothing(client):
    person = "u_" + uuid.uuid4().hex
    first = await client.get("/v1/account", headers=_auth(person))
    assert first.status_code == 200
    body = first.json()
    # Every person gets a private handle of their own on first use (D54).
    assert body.pop("handle")
    assert body.pop("handle_rename_after") is None
    assert body == {"account_role": None, "has_practice": False, "is_operator": False,
                    "is_guest": False, "preferred_language": "en", "chat_languages": ["en"]}
    chosen = await client.put(
        "/v1/account/role", json={"account_role": "professional"}, headers=_auth(person))
    assert chosen.status_code == 200 and chosen.json()["account_role"] == "professional"
    # Choosing "professional" is not a practice: no profile, no review inbox access granted.
    assert chosen.json()["has_practice"] is False
    again = (await client.get("/v1/account", headers=_auth(person))).json()
    assert again["account_role"] == "professional"
    assert (await client.put("/v1/account/role", json={"account_role": "client"},
                             headers=_auth(person))).status_code == 422
    other = "u_" + uuid.uuid4().hex
    assert (await client.get("/v1/account", headers=_auth(other))).json()["account_role"] is None
    firm = await _publish_professional(client, name="Role Check Firm")
    owner_account = await client.get("/v1/account", headers=_auth(firm["sub"]))
    assert owner_account.json()["has_practice"] is True


@requires_pg
async def test_account_language_is_saved_and_only_offered_languages_are_accepted(client):
    from app.services import languages

    person = "u_" + uuid.uuid4().hex
    assert (await client.get("/v1/account", headers=_auth(person))).json()[
        "preferred_language"] == "en"
    saved = await client.put("/v1/account/language", json={"language": "EN"}, headers=_auth(person))
    assert saved.status_code == 200 and saved.json()["preferred_language"] == "en"
    not_offered = next(lang.code for lang in languages.LANGUAGES if not lang.offered)
    refused = await client.put(
        "/v1/account/language", json={"language": not_offered}, headers=_auth(person))
    assert refused.status_code == 422
    assert (await client.put("/v1/account/language", json={"language": "xx"},
                             headers=_auth(person))).status_code == 422
    assert (await client.get("/v1/account", headers=_auth(person))).json()[
        "preferred_language"] == "en"


def test_stored_looks_parse_with_or_without_a_shape():
    from app.api.network import _parse_appearance

    assert _parse_appearance("owl:violet").shape == "pebble"  # saved before shapes
    assert _parse_appearance("owl:violet:hex").shape == "hex"
    for bad in (None, "", "owl", "owl:violet:ghost", "owl:violet:hex:extra", "robot:violet"):
        assert _parse_appearance(bad) is None
