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
