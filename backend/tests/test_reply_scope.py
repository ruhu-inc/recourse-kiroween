"""Professional replies carry a non-substantive scope until screening exists (task 8.10).

Driven through the real API and worker. The scope is a label the professional
picks and the server validates; these tests show what the server refuses and
records, not that free text matches its label."""
import uuid

import pytest
from sqlalchemy import func, select

from app.core.capabilities import capability_report
from app.core.config import get_settings
from app.llm.mock_provider import MockProvider
from app.models.network import AgentMessage, HumanReview
from app.workers import processor
from tests.conftest import SCOPE, requires_pg
from tests.conftest import auth_headers as _auth
from tests.test_api_network_e2e import (  # noqa: F401  (client is a fixture)
    OPERATOR,
    _console_publish,
    _preview_and_grant,
    client,
)

pytestmark = requires_pg


async def _held_request(client):  # noqa: F811
    firm = await _console_publish(client, "Firm S", '{"service_query": "human_required"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [],
                                       question="What does a consultation involve?")
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    sent = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                             headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "q1",
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "service query", "payload": "What does a consultation involve?",
        "mandate_id": mandate, "disclosed_fact_keys": []})
    assert sent.status_code == 202, sent.text
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    inbox = (await client.get("/v1/reviews/inbox", headers=_auth(firm["sub"]))).json()
    return firm, user, inq["id"], sent.json()["job_id"], thread, inbox["reviews"][0]


async def _count_results(client, thread):  # noqa: F811
    async with client.maker() as s:
        return await s.scalar(select(func.count()).select_from(AgentMessage).where(
            AgentMessage.thread_id == thread, AgentMessage.message_type == "result"))


async def _job(client, user, job_id):  # noqa: F811
    return (await client.get(f"/v1/agent-network/jobs/{job_id}", headers=_auth(user))).json()


async def test_approved_review_with_an_allowed_scope_is_delivered_and_labelled(client):  # noqa: F811
    firm, user, inquiry_id, job_id, thread, review = await _held_request(client)
    r = await client.post(f"/v1/reviews/{review['review_id']}/approve",
                          headers=_auth(firm["sub"]), json={
        "approved_content": review["draft_content"], "reply_scope": "scheduling"})
    assert r.status_code == 200, r.text
    job = await _job(client, user, job_id)
    assert job["reply_text"] == review["draft_content"]
    assert job["reply_scope"] == "scheduling" and job["provenance"] == "human_reviewed"
    timeline = (await client.get(f"/v1/inquiries/{inquiry_id}/timeline",
                                 headers=_auth(user))).json()
    replies = [t for t in timeline["turns"] if t["kind"] == "reply"]
    assert [t["data"]["reply_scope"] for t in replies] == ["scheduling"]


@pytest.mark.parametrize("scope,status,code", [
    (None, 422, "reply_scope_required"),
    ("", 422, "reply_scope_required"),
    ("legal_advice", 409, "screening_required"),
    ("opinion", 409, "screening_required"),
    ("anything_else", 409, "screening_required"),
])
async def test_approval_without_an_allowed_scope_is_refused_and_stays_pending(  # noqa: F811
    client, scope, status, code,  # noqa: F811
):
    firm, user, _, job_id, thread, review = await _held_request(client)
    body = {"approved_content": review["draft_content"]}
    if scope is not None:
        body["reply_scope"] = scope
    r = await client.post(f"/v1/reviews/{review['review_id']}/approve",
                          headers=_auth(firm["sub"]), json=body)
    assert r.status_code == status and r.json()["code"] == code, r.text
    assert await _count_results(client, thread) == 0
    async with client.maker() as s:
        assert (await s.get(HumanReview, review["review_id"])).state == "pending"
    assert (await _job(client, user, job_id))["reply_text"] is None


async def _takeover(client, firm, review_id):  # noqa: F811
    path = f"/v1/reviews/{review_id}/conversation"
    ctx = (await client.get(path, headers=_auth(firm["sub"]))).json()

    async def act(action, text="", **extra):
        ctx = (await client.get(path, headers=_auth(firm["sub"]))).json()
        return await client.post(path, headers=_auth(firm["sub"]), json={
            "operation_id": uuid.uuid4().hex, "action": action, "text": text,
            "expected_revision": ctx["revision"], "exchange_hash": ctx["exchange_hash"],
            "originating_message_id": ctx["originating_message_id"], **extra})
    assert ctx["can_reply"]
    assert (await act("takeover")).status_code == 200
    return act


async def test_human_reply_with_an_allowed_scope_is_delivered_and_labelled(client):  # noqa: F811
    firm, user, inquiry_id, job_id, thread, review = await _held_request(client)
    act = await _takeover(client, firm, review["review_id"])
    ok = await act("human_reply", "A consultation is a first call to discuss the matter.",
                   reply_scope="service_information")
    assert ok.status_code == 200, ok.text
    job = await _job(client, user, job_id)
    assert job["outcome"] == "human_answered" and job["reply_scope"] == "service_information"
    timeline = (await client.get(f"/v1/inquiries/{inquiry_id}/timeline",
                                 headers=_auth(user))).json()
    replies = [t for t in timeline["turns"] if t["kind"] == "reply"]
    assert [t["data"]["reply_scope"] for t in replies] == ["service_information"]


@pytest.mark.parametrize("extra,status,code", [
    ({}, 422, "reply_scope_required"),
    ({"reply_scope": ""}, 422, "reply_scope_required"),
    ({"reply_scope": "legal_advice"}, 409, "screening_required"),
    ({"reply_scope": "opinion"}, 409, "screening_required"),
    ({"reply_scope": "unknown"}, 409, "screening_required"),
])
async def test_human_reply_without_an_allowed_scope_is_refused_and_nothing_is_sent(  # noqa: F811
    client, extra, status, code,  # noqa: F811
):
    firm, user, _, job_id, thread, review = await _held_request(client)
    act = await _takeover(client, firm, review["review_id"])
    refused = await act("human_reply", "You should terminate the contract now.", **extra)
    assert refused.status_code == status and refused.json()["code"] == code, refused.text
    assert await _count_results(client, thread) == 0
    assert (await _job(client, user, job_id))["reply_text"] is None
    # An allowed scope still works afterwards: the refusal changed no control state.
    ok = await act("human_reply", "We offer a first consultation.", reply_scope=SCOPE)
    assert ok.status_code == 200, ok.text


async def test_a_scope_on_takeover_is_rejected(client):  # noqa: F811
    firm, _, _, _, _, review = await _held_request(client)
    path = f"/v1/reviews/{review['review_id']}/conversation"
    ctx = (await client.get(path, headers=_auth(firm["sub"]))).json()
    r = await client.post(path, headers=_auth(firm["sub"]), json={
        "operation_id": uuid.uuid4().hex, "action": "takeover", "text": "",
        "expected_revision": ctx["revision"], "exchange_hash": ctx["exchange_hash"],
        "originating_message_id": ctx["originating_message_id"], "reply_scope": SCOPE})
    assert r.status_code == 409


async def test_capability_report_states_substantive_responses_are_gated(client):  # noqa: F811
    entry = capability_report(get_settings())["capabilities"][
        "professional.substantive_responses"]
    assert entry["state"] == "gated" and entry["task"] == "8.10"
    assert "conflict screening" in entry["detail"] and "disclosure consent" in entry["detail"]
    assert set(entry["allowed_reply_scopes"]) == {
        "service_information", "scheduling", "intake_question"}
    api = (await client.get("/v1/operator/capabilities", headers=_auth(OPERATOR))).json()
    assert api["capabilities"]["professional.substantive_responses"]["state"] == "gated"
