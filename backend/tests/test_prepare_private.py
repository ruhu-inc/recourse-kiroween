"""prepare_only produces a private draft for the owning professional (docs/09).

It is never transmitted: no reply is pending for the client, the lawyer sees the
draft without any approve/send action, and a decision attempt changes nothing.
Driven through the real API and worker."""
import uuid

from sqlalchemy import func, select

from app.llm.mock_provider import MockProvider
from app.models.network import AgentMessage, HumanReview
from app.workers import processor
from tests.conftest import SCOPE, requires_pg
from tests.conftest import auth_headers as _auth
from tests.test_api_network_e2e import (  # noqa: F401  (client is a fixture)
    _console_publish,
    _preview_and_grant,
    client,
)

pytestmark = requires_pg


async def _send_prepare_only(client):  # noqa: F811
    firm = await _console_publish(client, "Firm P", '{"service_query": "prepare_only"}')
    user = "user_" + uuid.uuid4().hex
    me = (await client.get("/v1/my-agent", headers=_auth(user))).json()["agent_id"]
    inq = (await client.post("/v1/inquiries", headers=_auth(user), json={
        "topic": "contract", "jurisdiction": "lagos"})).json()
    mandate = await _preview_and_grant(client, user, me, [firm], inq["id"], [],
                                       question="Do you review contracts?")
    thread = (await client.post("/v1/agent-network/threads", headers=_auth(user), json={
        "initiator_agent_id": me, "recipient_agent_id": firm["agent_id"],
        "matter_id": inq["id"]})).json()["thread_id"]
    sent = await client.post(f"/v1/agent-network/messages?acting_agent_id={me}",
                             headers=_auth(user), json={
        "thread_id": thread, "client_message_id": "q1",
        "recipient_agent_id": firm["agent_id"], "message_type": "service_query",
        "purpose": "service query", "payload": "Do you review contracts?",
        "mandate_id": mandate, "disclosed_fact_keys": []})
    assert sent.status_code == 202, sent.text
    async with client.maker() as s:
        while await processor.run_once(s, MockProvider()) is not None:
            pass
    return firm, user, inq["id"], sent.json()["job_id"], thread


async def test_prepare_only_is_private_end_to_end(client):  # noqa: F811
    firm, user, inquiry_id, job_id, thread = await _send_prepare_only(client)

    # Client: honest state, nothing pending, nothing delivered.
    job = (await client.get(f"/v1/agent-network/jobs/{job_id}", headers=_auth(user))).json()
    assert job["outcome"] == "prepared_private"
    assert job["waiting_for_review"] is False and job["review_opened"] is False
    assert job["reply_text"] is None and job["reply_message_id"] is None
    timeline = (await client.get(f"/v1/inquiries/{inquiry_id}/timeline",
                                 headers=_auth(user))).json()
    kinds = [t["kind"] for t in timeline["turns"]]
    assert "prepared_private" in kinds and "waiting" not in kinds
    turn = next(t for t in timeline["turns"] if t["kind"] == "prepared_private")
    assert "private_draft_id" not in turn["data"] and not turn["data"].get("review_id")

    # Lawyer: sees the private draft, with no pending review to approve.
    inbox = (await client.get("/v1/reviews/inbox", headers=_auth(firm["sub"]))).json()
    assert inbox["reviews"] == []
    assert len(inbox["private_drafts"]) == 1
    draft = inbox["private_drafts"][0]
    assert draft["draft_content"]
    # Another professional and the client never see it.
    assert (await client.get("/v1/reviews/inbox", headers=_auth(user))).json()[
        "private_drafts"] == []

    # No approve or reject path: both are refused and nothing is sent.
    approve_body = {"reply_scope": SCOPE, "approved_content": draft["draft_content"]}
    for action, body in (("approve", approve_body), ("reject", None)):
        r = await client.post(f"/v1/reviews/{draft['review_id']}/{action}",
                              headers=_auth(firm["sub"]), json=body)
        assert r.status_code == 409, r.text
    async with client.maker() as s:
        review = await s.get(HumanReview, draft["review_id"])
        assert review.state == "prepared_private" and review.sent_message_id is None
        replies = await s.scalar(select(func.count()).select_from(AgentMessage).where(
            AgentMessage.thread_id == thread, AgentMessage.message_type == "result"))
        assert replies == 0
    # Still not delivered after the attempts.
    job = (await client.get(f"/v1/agent-network/jobs/{job_id}", headers=_auth(user))).json()
    assert job["reply_text"] is None
