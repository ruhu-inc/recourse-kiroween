# ruff: noqa: F811 - pytest injects the imported shared fixtures by name.
"""Free-form requests use the real task, budget, lease and proposal boundaries."""

import json
import uuid

import pytest
from sqlalchemy import select

from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.models.builder import AgentBuilderDraft, BuilderGeneration
from app.models.durable import ModelCall, ProcessingJob
from app.workers import processor
from tests.conftest import requires_pg
from tests.test_agent_builder import setup
from tests.test_api_professional import client  # noqa: F401

pytestmark = requires_pg


class ProposalProvider(MockProvider):
    def __init__(self, proposal):
        super().__init__()
        self.proposal = proposal
        self.calls = 0

    async def complete(self, messages, *, role=ModelRole.PRIMARY, temperature=0.2, max_tokens=None):
        self.calls += 1
        return self.result(messages, json.dumps(self.proposal), role=role)


def proposal():
    return {
        "message": "I propose handling service enquiries. What are your approved services?",
        "config": {"purpose": "Handle service enquiries"},
        "policy": {},
        "requirements": [
            {
                "meaning": "Handle service enquiries",
                "source_quote": "service enquiries",
                "target": "purpose",
                "rule_ids": [],
            }
        ],
        "clarification": "Which services are approved?",
    }


async def generate(client, headers, profile, draft):
    response = await client.post(
        f"/v1/professional/profiles/{profile['id']}/builder/generations",
        headers=headers,
        json={
            "expected_revision": draft["revision"],
            "operation_id": uuid.uuid4().hex,
            "message": "Handle service enquiries",
            "max_tokens": 30000,
            "max_model_calls": 3,
            "max_cost_usd_nanos": 50000000,
        },
    )
    assert response.status_code == 202, response.text
    return response.json()


async def test_ai_generation_is_budgeted_private_and_never_applies_or_publishes(client, session):
    headers, profile, draft = await setup(client)
    queued = await generate(client, headers, profile, draft)
    claim = await processor.claim_job(session, queued["job_id"])
    assert claim
    provider = ProposalProvider(proposal())
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "proposed"
    current = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    assert current["values"] == {} and current["state"] == "needs_clarification"
    assert current["candidate"]["proposal"]["config"]["purpose"] == "Handle service enquiries"
    receipts = (
        (await session.execute(select(ModelCall).where(ModelCall.job_id == queued["job_id"])))
        .scalars()
        .all()
    )
    assert receipts and all(
        r.state == "settled" and r.allowance_status == "bound" for r in receipts
    )
    from app.core.config import get_settings

    assert receipts[0].max_output_tokens == get_settings().builder_max_output_tokens
    request = await session.get(BuilderGeneration, queued["generation_id"])
    assert request.actor_user_id and request.draft_id == current["id"]
    assert provider.calls == 1


async def test_unknown_requirement_quote_fails_closed_and_does_not_change_draft(client, session):
    headers, profile, draft = await setup(client)
    queued = await generate(client, headers, profile, draft)
    content = proposal()
    content["requirements"][0]["source_quote"] = "An instruction nobody supplied"
    claim = await processor.claim_job(session, queued["job_id"])
    result = await processor.process(session, ProposalProvider(content), claim)
    assert result["outcome"] == "failed"
    job = await session.get(ProcessingJob, queued["job_id"], populate_existing=True)
    assert job.state == "failed"
    row = await session.get(AgentBuilderDraft, draft["id"], populate_existing=True)
    assert json.loads(row.candidate) == {} and json.loads(row.values) == {}


async def test_cancelled_generation_cannot_call_model_or_apply_a_proposal(client, session):
    headers, profile, draft = await setup(client)
    queued = await generate(client, headers, profile, draft)
    base = (
        f"/v1/professional/profiles/{profile['id']}/builder/generations/{queued['generation_id']}"
    )
    assert (await client.post(base + "/cancel", headers=headers)).status_code == 200
    assert (await client.get(base, headers=headers)).json()["state"] == "cancelled"
    assert await processor.claim_job(session, queued["job_id"]) is None
    assert not list((await session.execute(select(ModelCall))).scalars())


async def test_generation_idempotency_and_conflicting_replay(client, session):
    headers, profile, draft = await setup(client)
    queued = await generate(client, headers, profile, draft)
    request = await session.get(BuilderGeneration, queued["generation_id"])
    body = {
        "expected_revision": draft["revision"],
        "operation_id": request.operation_id,
        "message": "Handle service enquiries",
        "max_tokens": 30000,
        "max_model_calls": 3,
        "max_cost_usd_nanos": 50000000,
    }
    url = f"/v1/professional/profiles/{profile['id']}/builder/generations"
    replay = await client.post(url, headers=headers, json=body)
    assert replay.status_code == 202 and replay.json()["job_id"] == queued["job_id"]
    assert (
        await client.post(url, headers=headers, json={**body, "message": "Different instructions"})
    ).status_code == 409


async def test_revoked_firm_editor_cannot_generate_but_can_cancel_their_own_job(client, session):
    from app.models.identity import User
    from tests.conftest import auth_headers

    owner, profile, draft = await setup(client, firm=True)
    user = User(auth_subject="temporary_builder", display_name="Temporary builder")
    session.add(user)
    await session.commit()
    member = f"/v1/professional/firms/{profile['organisation_id']}/members/{user.id}"
    assert (
        await client.put(
            member,
            headers=owner,
            json={"permissions": ["edit"], "active": True, "expected_revision": 0},
        )
    ).status_code == 200
    staff = auth_headers("temporary_builder")
    queued = await generate(client, staff, profile, draft)
    assert (
        await client.put(
            member, headers=owner, json={"permissions": [], "active": False, "expected_revision": 1}
        )
    ).status_code == 200
    base = (
        f"/v1/professional/profiles/{profile['id']}/builder/generations/{queued['generation_id']}"
    )
    assert (await client.get(base, headers=staff)).status_code == 200
    assert (await client.post(base + "/cancel", headers=staff)).status_code == 200
    assert (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=staff)
    ).status_code == 404


async def test_nullable_optional_policy_fields_do_not_create_an_advanced_policy(client, session):
    from tests.test_agent_builder import act, complete

    headers, profile, draft = await setup(client)
    draft = await complete(client, headers, profile, draft)
    queued = await generate(client, headers, profile, draft)
    content = {
        "message": "Confirm availability",
        "config": {"availability": "Confirm with a human"},
        "policy": {"rules": None, "review": None, "limits": None},
        "requirements": [
            {
                "meaning": "Confirm availability",
                "source_quote": "service enquiries",
                "target": "availability",
            }
        ],
    }
    await processor.process(
        session, ProposalProvider(content), await processor.claim_job(session, queued["job_id"])
    )
    draft = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    draft = (await act(client, headers, profile, draft, "confirm")).json()
    response = await act(client, headers, profile, draft, "simulate")
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "ready_for_approval"


async def test_cancellation_during_model_work_retains_usage_without_applying_it(client, session):
    headers, profile, draft = await setup(client)
    queued = await generate(client, headers, profile, draft)
    url = (
        f"/v1/professional/profiles/{profile['id']}/builder/generations/"
        f"{queued['generation_id']}/cancel"
    )

    class CancelProvider(ProposalProvider):
        async def complete(self, *args, **kwargs):
            assert (await client.post(url, headers=headers)).status_code == 200
            return await super().complete(*args, **kwargs)

    claim = await processor.claim_job(session, queued["job_id"])
    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, CancelProvider(proposal()), claim)
    await session.rollback()
    current = (
        await client.get(f"/v1/professional/profiles/{profile['id']}/builder", headers=headers)
    ).json()
    assert not current["candidate"] and not current["values"]
    receipts = list(
        (
            await session.execute(select(ModelCall).where(ModelCall.job_id == queued["job_id"]))
        ).scalars()
    )
    assert len(receipts) == 1 and receipts[0].state == "settled"


async def test_insufficient_generation_budget_closes_without_a_model_call(client, session):
    headers, profile, draft = await setup(client)
    response = await client.post(
        f"/v1/professional/profiles/{profile['id']}/builder/generations",
        headers=headers,
        json={
            "operation_id": "budget_stop",
            "expected_revision": draft["revision"],
            "message": "Handle service enquiries",
            "max_tokens": 30000,
            "max_model_calls": 3,
            "max_cost_usd_nanos": 1,
        },
    )
    assert response.status_code == 202, response.text
    queued = response.json()
    claim = await processor.claim_job(session, queued["job_id"])
    from dataclasses import replace

    class MeteredProvider(ProposalProvider):
        async def plan_completion(self, *args, **kwargs):
            return replace(
                await super().plan_completion(*args, **kwargs),
                input_rate_usd_nanos=100,
                output_rate_usd_nanos=100,
            )

    provider = MeteredProvider(proposal())
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed", result
    assert provider.calls == 0
    assert (
        await session.get(ProcessingJob, queued["job_id"], populate_existing=True)
    ).state == "failed"


async def test_builder_only_response_cap_cannot_be_used_for_a_client_task(session):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.llm.base import ModelBudgetUnavailable
    from app.llm.task_provider import TaskModelProvider
    from tests.test_model_budget import MESSAGES, _work

    _, task, claim = await _work(session)
    provider = TaskModelProvider(
        MockProvider(),
        sessions=async_sessionmaker(session.bind, expire_on_commit=False),
        task_id=task.id,
        job_id=claim.job_id,
        lease_token=claim.lease_token,
        private_builder=True,
    )
    with pytest.raises(ModelBudgetUnavailable, match="private job"):
        await provider.complete(MESSAGES)
    assert not list((await session.execute(select(ModelCall))).scalars())
