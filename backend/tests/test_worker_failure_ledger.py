"""Negative completion and recovery cannot grant output authority or erase usage."""
import json
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.conversation import ConversationTurn
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    OutboxEvent,
    ProcessingJob,
    TaskProjection,
)
from app.models.identity import AgentIdentity
from app.models.inquiry import Fact
from app.models.network import AgentMandate, AgentMessage, HumanReview
from app.services import durable_step, model_budget, task_projection, task_service, worker_failure
from app.workers import processor
from app.workers.service import process_job_request
from tests.conftest import requires_pg
from tests.test_conversation_work import Provider, accepted
from tests.test_model_budget import _plan, _work

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def private_claim(session):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    claim = await processor.claim_job(session, job_id)
    return task_id, claim


async def expire_claim(session, task_id, job_id, *, exhausted=False):
    expiry = await task_service.database_time(session) - timedelta(seconds=1)
    task = await session.get(DurableTask, task_id, populate_existing=True)
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    task.lease_expires_at = job.lease_expires_at = expiry
    if exhausted:
        job.attempts = processor.MAX_ATTEMPTS
    await session.commit()


async def test_private_agent_revocation_records_only_denied_failure_progress(session):
    task_id, claim = await private_claim(session)
    task = await session.get(DurableTask, task_id)
    actor = await session.get(AgentIdentity, task.agent_id)
    actor.status = "suspended"
    await session.commit()
    provider = Provider()
    outcome = await processor.process(session, provider, claim)
    step = (await session.execute(select(ApplicationStepCommit))).scalar_one()
    decision = (await session.execute(select(AuthorityDecision))).scalar_one()
    task = await session.get(DurableTask, task_id, populate_existing=True)
    job = await session.get(ProcessingJob, claim.job_id, populate_existing=True)
    assert outcome["outcome"] == "failed" and not provider.calls
    assert task.state == job.state == "failed" and task.stop_reason == outcome["reason"]
    assert task.state_revision == step.state_revision == 1
    assert task.lease_expires_at is job.lease_expires_at is None
    assert decision.decision == "deny" and decision.action_type == "worker_failure_record"
    authority = json.loads(decision.snapshot)
    assert authority["agent_status"] == "suspended"
    assert authority["permitted_effects"] == ["record_failure"]
    assert outcome["reason"] not in decision.snapshot
    assert (await session.get(TaskProjection, task_id)).step_commit_id == step.id
    assert await count(session, Fact) == await count(session, OutboxEvent) == 0
    assert await count(session, ConversationTurn) == 1 and await count(session, ModelCall) == 0


async def test_revoked_peer_mandate_cannot_become_a_positive_authority_receipt(session):
    root, task, claim = await _work(session)
    task_id = task.id
    mandate = await session.get(AgentMandate, root.mandate_id)
    mandate.state = "revoked"
    await session.commit()
    result = await processor.process(session, Provider(), claim)
    decision = (await session.execute(select(AuthorityDecision))).scalar_one()
    assert result["outcome"] == "failed" and decision.decision == "deny"
    assert json.loads(decision.snapshot)["mandate_state"] == "revoked"
    assert (await session.get(DurableTask, task_id)).state == "waiting_for_user"
    assert await count(session, ModelCall) == await count(session, HumanReview) == 0
    assert await count(session, AgentMessage) == 1


async def test_failure_has_the_same_revision_guard_as_success(session, monkeypatch):
    task_id, claim = await private_claim(session)
    original = worker_failure.commit_failure

    async def stale(connection, req, *, reason):
        return await original(connection, replace(req, expected_state_revision=99), reason=reason)

    monkeypatch.setattr(worker_failure, "commit_failure", stale)
    with pytest.raises(processor.StaleJobLeaseError):
        await worker_failure.record(session, claim, reason="synthetic denied work")
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.state == "queued" and task.state_revision == 0 and task.stop_reason is None
    assert (await session.get(ProcessingJob, claim.job_id)).state == "running"
    assert await count(session, ApplicationStepCommit) == 0
    assert await count(session, AuthorityDecision) == 0


async def test_old_worker_cannot_record_failure_over_replacement_work(session):
    task_id, old = await private_claim(session)
    await expire_claim(session, task_id, old.job_id)
    replacement = await processor.claim_job(session, old.job_id)
    with pytest.raises(processor.StaleJobLeaseError):
        await worker_failure.record(session, old, reason="stale worker failure")
    assert await count(session, ApplicationStepCommit) == 0
    current = await worker_failure.record(session, replacement, reason="current worker failure")
    assert current["reason"] == "current worker failure"
    assert await count(session, ApplicationStepCommit) == 1


async def test_failure_commit_rolls_back_with_its_job_fence(session, monkeypatch):
    task_id, claim = await private_claim(session)
    original = processor.stage_completion

    async def interrupted(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic crash before failure commit")

    monkeypatch.setattr(processor, "stage_completion", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await worker_failure.record(session, claim, reason="synthetic denied work")
    assert await count(session, ApplicationStepCommit) == 0
    assert await count(session, AuthorityDecision) == 0
    assert (await session.get(DurableTask, task_id)).state_revision == 0
    assert (await session.get(ProcessingJob, claim.job_id)).state == "running"


async def test_committed_failure_projection_recovers_without_generation(session, monkeypatch):
    task_id, claim = await private_claim(session)
    original = task_projection.recover_job

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic crash before projection")

    monkeypatch.setattr(task_projection, "recover_job", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await worker_failure.record(session, claim, reason="synthetic denied work")
    await session.rollback()
    assert (await session.get(ProcessingJob, claim.job_id)).state == "failed"
    assert await count(session, TaskProjection) == 0
    monkeypatch.setattr(task_projection, "recover_job", original)
    provider = Provider()
    response = await process_job_request(session, provider, get_settings(), claim.job_id)
    assert json.loads(response.body)["result"] == "already_completed" and not provider.calls
    assert await session.get(TaskProjection, task_id) is not None
    assert await count(session, AuthorityDecision) == 1


async def test_denial_replay_is_read_only_and_changed_reason_conflicts(session, monkeypatch):
    _, claim = await private_claim(session)
    captured = []
    original = worker_failure.commit_failure

    async def capture(connection, req, *, reason):
        captured.append(req)
        return await original(connection, req, reason=reason)

    monkeypatch.setattr(worker_failure, "commit_failure", capture)
    outcome = await worker_failure.record(session, claim, reason="synthetic denied work")
    assert await worker_failure.record(session, claim, reason="synthetic denied work") == outcome
    with pytest.raises(durable_step.StepConflictError):
        await worker_failure.record(session, claim, reason="different failure")
    with pytest.raises(durable_step.StepConflictError):
        await durable_step.commit_step(session, captured[0])
    assert await count(session, ApplicationStepCommit) == 1
    assert await count(session, AuthorityDecision) == 1


async def test_failure_interface_rejects_actions_and_discards_staged_memory(session, monkeypatch):
    task_id, claim = await private_claim(session)
    task = await session.get(DurableTask, task_id)
    matter_id = task.matter_id
    captured = []
    original = worker_failure.commit_failure

    async def capture(connection, req, *, reason):
        captured.append(req)
        session.add(Fact(inquiry_id=matter_id, key="leak", value="must not commit",
                         origin="user_assertion"))
        return await original(connection, req, reason=reason)

    monkeypatch.setattr(worker_failure, "commit_failure", capture)
    with pytest.raises(ValueError, match="after the step guard"):
        await worker_failure.record(session, claim, reason="synthetic denied work")
    assert await count(session, Fact) == 0 and await count(session, ApplicationStepCommit) == 0
    for change in ({"message_cost": 1}, {"next_state": "succeeded"},
                   {"outbox_type": "send", "outbox_payload": {}, "outbox_idempotency_key": "send"}):
        with pytest.raises(ValueError, match="diagnostic bookkeeping"):
            await original(session, replace(captured[0], **change), reason="synthetic denied work")
    assert await count(session, OutboxEvent) == 0


async def test_denial_projection_rejects_even_consistently_hashed_output_fields(session):
    task_id, claim = await private_claim(session)
    await worker_failure.record(session, claim, reason="synthetic denied work")
    projection = await session.get(TaskProjection, task_id)
    await session.delete(projection)
    step = (await session.execute(select(ApplicationStepCommit))).scalar_one()
    snapshot = json.loads(step.output_snapshot)
    snapshot["fact_ids"] = ["synthetic forbidden artifact"]
    step.output_snapshot = json.dumps(snapshot)
    step.snapshot_hash = durable_step.hash_payload(snapshot)
    step.projection_state = "pending"
    await session.commit()
    provider = Provider()
    response = await process_job_request(session, provider, get_settings(), claim.job_id)
    assert json.loads(response.body)["result"] == "already_completed" and not provider.calls
    await session.refresh(step)
    assert step.projection_state == "reconciliation_required"
    assert await count(session, TaskProjection) == 0 and await count(session, Fact) == 0


async def test_exhausted_recovery_keeps_uncertain_usage_and_deduplicates_failure(session):
    root, task, claim = await _work(session)
    task_id, root_id = task.id, root.id
    reservation = await model_budget.reserve(
        session, task_id=task_id, job_id=claim.job_id, lease_token=claim.lease_token,
        call_key="uncertain", input_hash="synthetic", plan=await _plan(),
    )
    await model_budget.uncertain(session, reservation.id, error_code="synthetic_unknown")
    await expire_claim(session, task_id, claim.job_id, exhausted=True)
    before = (await session.get(DurableTask, root_id)).tokens_reserved
    assert await worker_failure.reconcile_exhausted(
        session, claim.job_id, max_attempts=processor.MAX_ATTEMPTS,
    )
    assert not await worker_failure.reconcile_exhausted(
        session, claim.job_id, max_attempts=processor.MAX_ATTEMPTS,
    )
    assert (await session.get(DurableTask, root_id)).tokens_reserved == before > 0
    assert (await session.get(ModelCall, reservation.id)).state == "uncertain"
    assert (await session.get(ProcessingJob, claim.job_id)).state == "failed"
    assert await count(session, ApplicationStepCommit) == 1
    assert await count(session, HumanReview) == 0


async def test_exhausted_recovery_never_steals_a_live_task_lease(session):
    task_id, claim = await private_claim(session)
    job = await session.get(ProcessingJob, claim.job_id)
    job.attempts = processor.MAX_ATTEMPTS
    job.lease_expires_at = await task_service.database_time(session) - timedelta(seconds=1)
    await session.commit()
    fence = (await session.get(DurableTask, task_id)).lease_fencing_token
    assert not await worker_failure.reconcile_exhausted(
        session, claim.job_id, max_attempts=processor.MAX_ATTEMPTS,
    )
    assert (await session.get(DurableTask, task_id)).lease_fencing_token == fence
    assert await count(session, ApplicationStepCommit) == 0


async def test_exhausted_claim_and_failure_roll_back_as_one_transaction(session, monkeypatch):
    task_id, claim = await private_claim(session)
    await expire_claim(session, task_id, claim.job_id, exhausted=True)
    fence = (await session.get(DurableTask, task_id)).lease_fencing_token
    original = processor.stage_completion

    async def interrupted(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic crash during negative recovery")

    monkeypatch.setattr(processor, "stage_completion", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await worker_failure.reconcile_exhausted(
            session, claim.job_id, max_attempts=processor.MAX_ATTEMPTS,
        )
    assert (await session.get(ProcessingJob, claim.job_id)).state == "running"
    assert (await session.get(DurableTask, task_id)).lease_fencing_token == fence
    assert await count(session, ApplicationStepCommit) == 0
    monkeypatch.setattr(processor, "stage_completion", original)
    assert await worker_failure.reconcile_exhausted(
        session, claim.job_id, max_attempts=processor.MAX_ATTEMPTS,
    )
