"""Authenticated synthetic control flow; no external provider or legal validation."""
import uuid

import pytest

from app.models.identity import User
from app.models.network import AgentMessage, HumanReview
from tests.conftest import auth_headers, requires_pg
from tests.test_api_network import client as client
from tests.test_thread_control import pending

pytestmark = requires_pg


@pytest.mark.usefixtures("client")
async def test_control_api_hides_other_firms_and_attributes_actual_human_reply(request, session):
    http = request.getfixturevalue("client")
    _, _, review_id, user_id = await pending(session)
    reviewer = await session.get(User, user_id)
    headers = auth_headers(reviewer.auth_subject)
    review = await session.get(HumanReview, review_id)
    origin = await session.get(AgentMessage, review.originating_message_id)
    from app.models.identity import AgentIdentity

    personal = await session.get(AgentIdentity, origin.sender_agent_id)
    owner = await session.get(User, personal.owner_user_id)
    owner_headers = auth_headers(owner.auth_subject)
    origin_id = origin.id
    from sqlalchemy import select

    from app.models.durable import ProcessingJob

    job_id = await session.scalar(select(ProcessingJob.id).where(
        ProcessingJob.message_id == origin_id))
    await session.commit()
    path = f"/v1/reviews/{review_id}/conversation"
    assert (await http.get(path)).status_code == 401
    assert (await http.get(path, headers=owner_headers)).status_code == 404
    context = (await http.get(path, headers=headers)).json()
    assert context["can_reply"] and len(context["messages"]) == 1

    async def act(action, text=""):
        context = (await http.get(path, headers=headers)).json()
        return await http.post(path, headers=headers, json={
            "operation_id": uuid.uuid4().hex, "action": action, "text": text,
            **({"reply_scope": "service_information"} if action == "human_reply" else {}),
            "expected_revision": context["revision"], "exchange_hash": context["exchange_hash"],
            "originating_message_id": context["originating_message_id"],
        })

    assert (await act("takeover")).status_code == 200
    held = (await http.get("/v1/human-conversations", headers=headers)).json()
    assert [item["review_id"] for item in held["conversations"]] == [review_id]
    assert (await http.get("/v1/human-conversations", headers=owner_headers)).json() == {
        "conversations": []}
    assert (await act("human_reply", "I can discuss the service options.")).status_code == 200
    status = await http.get(f"/v1/agent-network/jobs/{job_id}", headers=owner_headers)
    assert status.status_code == 200
    assert status.json()["outcome"] == "human_answered"
    assert status.json()["provenance"] == "human_authored"
    assert status.json()["reviewer_display_name"] == "Lawyer"
    assert status.json()["human_control"] is True
    assert (await http.get(path + "?before=missing", headers=headers)).status_code == 409
    assert (await act("resume", "The professional outlined available service options.")
            ).status_code == 200
    assert (await http.get("/v1/human-conversations", headers=headers)).json() == {
        "conversations": []}


@pytest.mark.usefixtures("client")
async def test_take_over_lists_once_by_subject_prefills_the_draft_and_allows_own_fee(
    request, session,
):
    """Manual test K3/K6/K8: after a take-over the conversation is named by what
    the enquirer asked, the reply box can start from the agent's prepared draft,
    no shared-document reader is offered when nothing was shared, and a firm
    member's own reply may state the firm's fee. A structural failure is refused
    with a plain reason, not a generic error."""
    http = request.getfixturevalue("client")
    _, _, review_id, user_id = await pending(session)
    reviewer = await session.get(User, user_id)
    headers = auth_headers(reviewer.auth_subject)
    draft = (await session.get(HumanReview, review_id)).draft_content
    await session.commit()
    path = f"/v1/reviews/{review_id}/conversation"

    async def act(action, text=""):
        context = (await http.get(path, headers=headers)).json()
        return await http.post(path, headers=headers, json={
            "operation_id": uuid.uuid4().hex, "action": action, "text": text,
            **({"reply_scope": "service_information"} if action == "human_reply" else {}),
            "expected_revision": context["revision"], "exchange_hash": context["exchange_hash"],
            "originating_message_id": context["originating_message_id"],
        })

    assert (await act("takeover")).status_code == 200
    context = (await http.get(path, headers=headers)).json()
    assert context["prepared_draft"] == draft
    assert context["shared_documents"] == []
    assert context["subject"]
    held = (await http.get("/v1/human-conversations", headers=headers)).json()["conversations"]
    listed = (await http.get("/v1/professional-conversations", headers=headers)).json()
    assert held[0]["subject"] == context["subject"]
    assert [c["subject"] for c in listed["conversations"]] == [context["subject"]]

    refused = await act("human_reply", "See [[src:not_given]] for details.")
    assert refused.status_code == 422, refused.text
    body = refused.json()
    problem = body.get("detail", body)
    assert problem["code"] == "reply_checks_failed"
    assert problem["reason"] == "output_unresolved_citation"
    assert "source" in problem["message"]

    sent = await act("human_reply", "A first consultation with us costs 25,000 naira.")
    assert sent.status_code == 200, sent.text
    context = (await http.get(path, headers=headers)).json()
    assert context["prepared_draft"] is None  # answered: nothing left to start from
