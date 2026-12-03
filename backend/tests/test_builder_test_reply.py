# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""The builder's Test tab writes a private, budgeted test reply (manual test B3)."""

import json
import uuid

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.models.builder import AgentBuilderDraft
from app.models.durable import ModelCall, ProcessingJob
from app.models.network import AgentMessage, HumanReview
from app.workers import processor
from tests.conftest import requires_pg
from tests.test_agent_builder import complete, setup
from tests.test_api_professional import client  # noqa: F401

pytestmark = requires_pg


class ReplyProvider(MockProvider):
    def __init__(self, text):
        super().__init__()
        self.text = text
        self.prompts = []

    async def complete(self, messages, *, role=ModelRole.PRIMARY, temperature=0.2, max_tokens=None):
        self.prompts.append(messages)
        return self.result(messages, self.text, role=role)


def body(draft, question="What does a first consultation cost?", **kw):
    return {
        "expected_revision": draft["revision"],
        "operation_id": uuid.uuid4().hex,
        "question": question,
        "request_type": "service_query",
        "max_tokens": 30000,
        "max_model_calls": 3,
        "max_cost_usd_nanos": 50000000,
        **kw,
    }


def url(profile):
    return f"/v1/professional/profiles/{profile['id']}/builder/test-replies"


async def run(client, session, headers, profile, draft, provider, **kw):
    response = await client.post(url(profile), headers=headers, json=body(draft, **kw))
    assert response.status_code == 202, response.text
    queued = response.json()
    claim = await processor.claim_job(session, queued["job_id"])
    assert claim
    await processor.process(session, provider, claim)
    status = await client.get(f"{url(profile)}/{queued['generation_id']}", headers=headers)
    assert status.status_code == 200, status.text
    return queued, status.json()


async def test_test_reply_is_model_written_checked_and_never_sent(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    provider = ReplyProvider(
        "I am the firm's AI assistant. Our consultation fee is 50,000 naira. What happened?"
    )
    queued, status = await run(client, session, headers, profile, draft, provider)
    assert status["state"] == "done" and status["question"].startswith("What does")
    result = status["result"]
    assert result["reply"] == provider.text
    # Automatic releases are off by default, and the fee was never confirmed.
    assert result["decision"] == "review"
    assert any("fee" in line and "confirmed" in line for line in result["checks"])
    assert any("switched on" in line for line in result["checks"])
    assert not any("_" in line for line in result["checks"])
    # The same prompt and firm configuration a real enquiry gets.
    system = provider.prompts[0][0].content
    assert "law firm's AI intake assistant" in system
    assert "Initial consultation" in system and "<untrusted_peer_message>" in (
        provider.prompts[0][1].content
    )
    # Budgeted and accounted like builder generation, under the builder's cap.
    receipts = list(
        (await session.execute(select(ModelCall).where(ModelCall.job_id == queued["job_id"])))
        .scalars()
    )
    assert len(receipts) == 1 and receipts[0].state == "settled"
    assert receipts[0].allowance_status == "bound"
    assert receipts[0].max_output_tokens == get_settings().builder_max_output_tokens
    # Nothing sent or queued for review, and the draft did not change.
    assert await session.scalar(select(func.count()).select_from(AgentMessage)) == 0
    assert await session.scalar(select(func.count()).select_from(HumanReview)) == 0
    row = await session.get(AgentBuilderDraft, draft["id"], populate_existing=True)
    assert row.revision == draft["revision"]
    view = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    assert view["generation"] is None and view["test_reply"] is None
    assert view["conversation"] == draft["conversation"]


async def test_review_words_and_case_mode_are_explained(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    _, status = await run(
        client, session, headers, profile, draft,
        ReplyProvider("A lawyer needs to answer this. Please tell us what happened."),
        question="They say they will take me to court", request_type="review_request",
    )
    checks = status["result"]["checks"]
    assert status["result"]["decision"] == "review"
    assert any("questions about a client's own case" in line for line in checks)


async def test_clean_service_reply_would_go_out_automatically_when_enabled(
    client, session, monkeypatch,
):
    monkeypatch.setenv("AUTONOMOUS_RELEASE_ENABLED", "true")
    get_settings.cache_clear()
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    _, status = await run(
        client, session, headers, profile, draft,
        ReplyProvider("I am the firm's AI assistant. We offer an initial consultation."),
        question="Do you offer consultations?",
    )
    assert status["result"]["decision"] == "automatic", status
    assert status["result"]["checks"] == []


async def test_pending_test_shows_separately_and_can_be_cancelled(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    queued = (await client.post(url(profile), headers=headers, json=body(draft))).json()
    view = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    # Not shown as a pending builder proposal.
    assert view["generation"] is None
    assert view["test_reply"]["generation_id"] == queued["generation_id"]
    # One builder request at a time.
    again = await client.post(url(profile), headers=headers, json=body(draft))
    assert again.status_code == 409
    base = f"{url(profile)}/{queued['generation_id']}"
    assert (await client.post(base + "/cancel", headers=headers)).status_code == 200
    assert await processor.claim_job(session, queued["job_id"]) is None
    status = (await client.get(base, headers=headers)).json()
    assert status["state"] == "cancelled" and status["result"] is None
    assert not list((await session.execute(select(ModelCall))).scalars())


async def test_incomplete_draft_and_stale_revision_are_refused(client, session):
    headers, profile, draft = await setup(client)
    response = await client.post(url(profile), headers=headers, json=body(draft))
    assert response.status_code == 409
    draft = await complete(client, headers, profile, draft)
    stale = await client.post(
        url(profile), headers=headers, json=body(draft, expected_revision=draft["revision"] - 1)
    )
    assert stale.status_code == 409


async def test_only_editors_can_test_or_read_a_test(client, session):
    from app.models.identity import User
    from tests.conftest import auth_headers

    owner, profile, draft = await setup(client, firm=True)
    draft = await complete(client, owner, profile, draft)
    user = User(auth_subject="reviewer_only_" + uuid.uuid4().hex[:8], display_name="Reviewer")
    session.add(user)
    await session.commit()
    member = f"/v1/professional/firms/{profile['organisation_id']}/members/{user.id}"
    assert (
        await client.put(
            member, headers=owner,
            json={"permissions": ["review"], "active": True, "expected_revision": 0},
        )
    ).status_code == 200
    reviewer = auth_headers(user.auth_subject)
    assert (
        await client.post(url(profile), headers=reviewer, json=body(draft))
    ).status_code == 404
    queued = (await client.post(url(profile), headers=owner, json=body(draft))).json()
    assert queued["generation_id"]
    status = await client.get(f"{url(profile)}/{queued['generation_id']}", headers=reviewer)
    assert status.status_code == 404


async def test_proposal_status_route_does_not_leak_test_reply(client, session):
    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    queued, _ = await run(
        client, session, headers, profile, draft, ReplyProvider("We offer consultations.")
    )
    job = await session.get(ProcessingJob, queued["job_id"], populate_existing=True)
    assert job.kind == "professional_builder" and job.state == "done"
    assert json.loads(job.outcome)["outcome"] == "test_reply"
    proposal = await client.get(
        f"/v1/professional/profiles/{profile['id']}/builder/generations/{queued['generation_id']}",
        headers=headers,
    )
    assert "reply" not in proposal.text


@pytest.mark.parametrize(
    "codes,expected",
    [
        (["escalation:keyword:court"], "It mentions “court”, one of your review words."),
        (["validator_hash"], "A platform check sends it to a lawyer's review first."),
    ],
)
def test_plain_words_for_checks(codes, expected):
    from app.services.builder_test_reply import explain

    assert explain(codes, "service_query") == [expected]
