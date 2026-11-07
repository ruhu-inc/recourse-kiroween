"""Professional step boundaries with synthetic data, not legal release evidence."""
import json
from dataclasses import replace

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.llm.mock_provider import MockProvider
from app.models.conversation import ConversationTurn
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    ProcessingJob,
    TaskProjection,
)
from app.models.inquiry import Inquiry
from app.models.network import AgentMandate, AgentMessage, HumanReview
from app.models.professional import AgentConfiguration, Verification
from app.services import professional_work, task_projection
from app.services.durable_step import commit_step, hash_payload
from app.workers import processor
from app.workers.service import process_job_request
from tests.conftest import requires_pg
from tests.test_model_budget import _work

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


class CountingProvider(MockProvider):
    def __init__(self):
        super().__init__()
        self.calls = 0

    async def complete(self, messages, **kwargs):
        self.calls += 1
        return await super().complete(messages, **kwargs)


async def test_review_commits_with_task_job_authority_and_recoverable_progress(session):
    _, task, claim = await _work(session)
    task_id = task.id
    result = await processor.process(session, MockProvider(), claim)
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    task = await session.get(DurableTask, task_id, populate_existing=True)
    step = (await session.execute(select(ApplicationStepCommit))).scalar_one()
    decision = (await session.execute(select(AuthorityDecision))).scalar_one()
    review = await session.get(HumanReview, result["review_id"])
    assert result["outcome"] == "review_opened" and job.state == "done"
    assert step.id == result["step_commit_id"] and step.job_id == job.id
    assert task.state == "waiting_for_lawyer" and task.state_revision == step.state_revision == 1
    assert task.lease_expires_at is None and job.lease_expires_at is None
    assert task.lease_fencing_token == step.fencing_token == job.task_fencing_token
    authority = json.loads(decision.snapshot)
    assert authority["configuration_id"] == review.configuration_id
    assert authority["professional_agent_id"] == review.reviewer_agent_id
    assert authority["gate"]["decision"] == "route_to_review"
    assert authority["reply_source_receipt_id"] is not None
    assert decision.action_type == "professional_result_commit"
    assert hash_payload(authority) == decision.snapshot_hash == step.authority_hash
    assert review.draft_content not in decision.snapshot
    assert review.draft_content not in step.output_snapshot
    assert (await session.get(TaskProjection, task_id)).step_commit_id == step.id
    assert await count(session, ModelCall) == await count(session, HumanReview) == 1
    assert await count(session, AgentMessage) == 1  # no unreviewed delivery


async def test_failed_task_guard_cannot_stage_review_or_timeline(session, monkeypatch):
    _, _, claim = await _work(session)
    writes = []

    async def stale(connection, request, *, authorize, apply):
        async def observe():
            writes.append(True)
            return await apply()
        return await commit_step(connection, replace(request, expected_state_revision=99),
                                 authorize=authorize, apply=observe)

    monkeypatch.setattr(professional_work, "commit_step", stale)
    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, MockProvider(), claim)
    assert not writes and await count(session, HumanReview) == 0
    assert await count(session, ConversationTurn) == await count(session, AuthorityDecision) == 0
    assert await count(session, ApplicationStepCommit) == 0
    assert await count(session, ModelCall) == 1


async def test_failure_after_outputs_rolls_back_every_application_row(session, monkeypatch):
    _, _, claim = await _work(session)
    original = processor.stage_completion

    async def interrupted(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic failure before application commit")

    monkeypatch.setattr(processor, "stage_completion", interrupted)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await processor.process(session, MockProvider(), claim)
    assert await count(session, HumanReview) == await count(session, ConversationTurn) == 0
    assert await count(session, ApplicationStepCommit) == 0
    assert await count(session, AuthorityDecision) == 0
    assert await count(session, ModelCall) == 1
    assert (await session.get(ProcessingJob, claim.job_id)).state == "running"


async def test_post_commit_crash_repairs_projection_without_new_spend(session, monkeypatch):
    _, task, claim = await _work(session)
    task_id = task.id
    provider = CountingProvider()
    original = task_projection.recover_job

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic crash before projection")

    monkeypatch.setattr(task_projection, "recover_job", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await processor.process(session, provider, claim)
    await session.rollback()
    assert (await session.get(ProcessingJob, claim.job_id, populate_existing=True)).state == "done"
    assert await count(session, HumanReview) == await count(session, AuthorityDecision) == 1
    assert await count(session, TaskProjection) == 0
    monkeypatch.setattr(task_projection, "recover_job", original)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as restarted:
        response = await process_job_request(restarted, provider, get_settings(), claim.job_id)
        assert json.loads(response.body)["result"] == "already_completed"
        assert await restarted.get(TaskProjection, task_id) is not None
    assert provider.calls == 1 and await count(session, ModelCall) == 1
    assert await count(session, HumanReview) == 1


@pytest.mark.parametrize("change", ["configuration", "verification", "matter", "message",
                                    "recipient", "message_type", "expiry"])
async def test_authority_or_input_change_during_generation_prevents_output(session, change):
    _, task, claim = await _work(session)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    task_id, matter_id = task.id, task.matter_id

    class ChangingProvider(MockProvider):
        async def complete(self, messages, **kwargs):
            async with maker() as other:
                if change == "configuration":
                    config = (await other.execute(select(AgentConfiguration))).scalar_one()
                    config.status = "revoked"
                elif change == "verification":
                    verification = (await other.execute(select(Verification))).scalar_one()
                    verification.state = "rejected"
                elif change == "expiry":
                    verification = (await other.execute(select(Verification))).scalar_one()
                    verification.expires_at = "not-a-date"
                elif change == "matter":
                    matter = await other.get(Inquiry, matter_id)
                    matter.revision += 1
                elif change in {"recipient", "message_type"}:
                    mandate = (await other.execute(select(AgentMandate))).scalar_one()
                    if change == "recipient":
                        mandate.allowed_recipient_agent_ids = ""
                    else:
                        mandate.allowed_message_types = "review_request"
                else:
                    job = await other.get(ProcessingJob, claim.job_id)
                    origin = await other.get(AgentMessage, job.message_id)
                    origin.payload = '{"question":"changed"}'
                await other.commit()
            return await super().complete(messages, **kwargs)

    result = await processor.process(session, ChangingProvider(), claim)
    assert result["outcome"] == "failed"
    assert await count(session, HumanReview) == 0 and await count(session, ModelCall) == 1
    step = (await session.execute(select(ApplicationStepCommit))).scalar_one()
    decision = (await session.execute(select(AuthorityDecision))).scalar_one()
    assert step.id == result["step_commit_id"] and step.state_after == "waiting_for_user"
    assert decision.decision == "deny" and decision.action_type == "worker_failure_record"
    current = await session.get(DurableTask, task_id, populate_existing=True)
    assert current.state == "waiting_for_user"


async def test_prohibited_result_records_decline_without_inference(session):
    _, _, claim = await _work(session)
    config = (await session.execute(select(AgentConfiguration))).scalar_one()
    config.action_modes = '{"service_query":"prohibited"}'
    from app.services.professional_service import compute_content_hash
    config.content_hash = compute_content_hash(config)
    await session.commit()
    provider = CountingProvider()
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "declined" and provider.calls == 0
    assert await count(session, ModelCall) == await count(session, HumanReview) == 0
    assert await count(session, AuthorityDecision) == 1
    assert await count(session, ApplicationStepCommit) == 1
