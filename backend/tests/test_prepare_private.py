"""prepare_only produces a draft a firm member reviews and sends (manual test K2).

The agent never sends it on its own: the client is told a reply is being
reviewed, the draft lands in the firm's review inbox (not a private, unsendable
list), and only an exact approval delivers it. Driven through the real API and
worker."""
import uuid

from sqlalchemy import func, select

from app.llm.mock_provider import MockProvider
from app.models.network import AgentMessage, HumanReview
from app.services import review_service as rv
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


async def test_prepare_only_draft_is_reviewed_then_sent_end_to_end(client):  # noqa: F811
    firm, user, inquiry_id, job_id, thread = await _send_prepare_only(client)

    # Client: told a reply is being reviewed; nothing delivered yet.
    job = (await client.get(f"/v1/agent-network/jobs/{job_id}", headers=_auth(user))).json()
    assert job["outcome"] == "review_opened"
    assert job["reply_text"] is None and job["reply_message_id"] is None
    timeline = (await client.get(f"/v1/inquiries/{inquiry_id}/timeline",
                                 headers=_auth(user))).json()
    kinds = [t["kind"] for t in timeline["turns"]]
    assert "waiting" in kinds and "prepared_private" not in kinds

    # Lawyer: the draft is in Needs review with its content, not a private draft.
    inbox = (await client.get("/v1/reviews/inbox", headers=_auth(firm["sub"]))).json()
    assert inbox["private_drafts"] == []
    assert len(inbox["reviews"]) == 1
    review = inbox["reviews"][0]
    assert review["content_available"] and review["draft_content"]
    # The client never sees it.
    assert (await client.get("/v1/reviews/inbox", headers=_auth(user))).json()["reviews"] == []
    async with client.maker() as s:
        replies = await s.scalar(select(func.count()).select_from(AgentMessage).where(
            AgentMessage.thread_id == thread, AgentMessage.message_type == "result"))
        assert replies == 0

    # Approve and send delivers exactly the reviewed text.
    approved = await client.post(
        f"/v1/reviews/{review['review_id']}/approve", headers=_auth(firm["sub"]),
        json={"reply_scope": SCOPE, "approved_content": review["draft_content"]})
    assert approved.status_code == 200, approved.text
    async with client.maker() as s:
        row = await s.get(HumanReview, review["review_id"])
        assert row.state == rv.APPROVED and row.sent_message_id is not None
    job = (await client.get(f"/v1/agent-network/jobs/{job_id}", headers=_auth(user))).json()
    assert job["reply_text"] == review["draft_content"]
