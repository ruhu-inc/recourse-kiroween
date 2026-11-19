"""Private output commit boundaries; fixtures do not establish live/legal authority."""

import hashlib
import json
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.models.conversation import ConversationExtraction, ConversationTurn
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    ProcessingJob,
    TaskProjection,
)
from app.models.inquiry import Fact
from app.services import conversation_work, durable_step, task_projection, task_service
from app.services.lease import acquire_lease
from app.workers import processor
from app.workers.service import process_job_request
from tests.conftest import requires_pg
from tests.test_conversation_work import Provider, accepted

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def finish(session, provider=None):
    _, _, request, job = await accepted(session)
    request_id, job_id, task_id = request.id, job.id, request.task_id
    claim = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider or Provider(), claim)
    return request_id, job_id, task_id, claim, result


async def test_private_commit_binds_task_job_authority_outputs_and_projection(session):
    request_id, job_id, task_id, _, result = await finish(session)
    task = await session.get(DurableTask, task_id, populate_existing=True)
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    step = (
        await session.execute(
            select(ApplicationStepCommit).where(
                ApplicationStepCommit.state_after == "succeeded",
            )
        )
    ).scalar_one()
    decision = (
        await session.execute(
            select(AuthorityDecision).where(
                AuthorityDecision.action_type == "private_preparation_commit",
            )
        )
    ).scalar_one()
    projection = await session.get(TaskProjection, task_id)
    assert task.state == "succeeded" and task.state_revision == step.state_revision == 2
    assert task.lease_expires_at is None and job.lease_expires_at is None
    assert job.task_fencing_token == step.fencing_token == task.lease_fencing_token
    assert step.job_id == job_id and step.id == result["step_commit_id"]
    assert step.projection_state == "projected" and task.checkpoint_id == step.id
    snapshot = json.loads(step.output_snapshot)
    assert snapshot["request_id"] == request_id and snapshot["outcome"] == result
    assert snapshot["fact_ids"] == list((await session.execute(select(Fact.id))).scalars())
    assert durable_step.hash_payload(snapshot) == step.snapshot_hash
    authority = json.loads(decision.snapshot)
    assert decision.action_type == "private_preparation_commit" and decision.decision == "allow"
    assert authority["schema"] == "private-preparation-authority-v1"
    assert authority["result_hash"] == snapshot["result_hash"] == step.result_hash
    assert durable_step.hash_payload(authority) == step.authority_hash == decision.snapshot_hash
    source = await session.get(ModelCall, authority["reply_source_receipt_id"])
    turn = await session.get(ConversationTurn, result["reply_turn_id"])
    assert source.result_hash == hashlib.sha256(turn.text.encode()).hexdigest()
    assert "I paid 50" not in decision.snapshot and turn.text not in step.output_snapshot
    projected = json.loads(projection.snapshot)
    assert projected["output"] == snapshot and projected["state_revision"] == 2
    assert durable_step.hash_payload(projected) == projection.snapshot_hash


async def test_failed_task_guard_never_invokes_the_application_writer(session, monkeypatch):
    _, _, _, job = await accepted(session)
    claim = await processor.claim_job(session, job.id)
    calls = []
    original = durable_step.commit_step

    async def wrong_revision(connection, request, *, authorize, apply):
        async def observed():
            calls.append("application write")
            return await apply()

        return await original(
            connection,
            replace(request, expected_state_revision=99),
            authorize=authorize,
            apply=observed,
        )

    monkeypatch.setattr(conversation_work, "commit_step", wrong_revision)
    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, Provider(), claim)
    assert calls == []
    assert await count(session, Fact) == await count(session, ApplicationStepCommit) == 0
    assert await count(session, AuthorityDecision) == await count(session, TaskProjection) == 0
    assert await count(session, ConversationTurn) == 1
    # The failed application guard cannot erase model work already performed.
    assert await count(session, ModelCall) == 1


async def test_failure_after_staged_outputs_rolls_back_step_and_authority(session, monkeypatch):
    _, _, _, job = await accepted(session)
    claim = await processor.claim_job(session, job.id)
    original = processor.stage_completion

    async def after_job_fence(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic failure before transaction commit")

    monkeypatch.setattr(processor, "stage_completion", after_job_fence)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await processor.process(session, Provider(), claim)
    assert await count(session, Fact) == 0
    assert await count(session, ApplicationStepCommit) == 1
    assert await count(session, AuthorityDecision) == 1
    assert await count(session, ConversationExtraction) == 1
    assert await count(session, ConversationTurn) == 1
    assert await count(session, ModelCall) == 2


async def test_crash_after_commit_recovers_projection_without_regeneration(session, monkeypatch):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    original = task_projection.recover_job

    async def interrupted(connection, identity):
        current = await connection.get(ProcessingJob, identity, populate_existing=True)
        if current.state == "done":
            raise RuntimeError("synthetic crash before projection")
        return await original(connection, identity)

    monkeypatch.setattr(task_projection, "recover_job", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await processor.process(session, provider, claim)
    await session.rollback()
    assert (await session.get(ProcessingJob, job_id, populate_existing=True)).state == "done"
    assert await count(session, ApplicationStepCommit) == 2
    assert await count(session, AuthorityDecision) == 2
    projection = await session.get(TaskProjection, task_id)
    assert projection.state_revision == 1
    assert await count(session, ConversationTurn) == 2
    monkeypatch.setattr(task_projection, "recover_job", original)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as restarted:
        response = await process_job_request(restarted, provider, get_settings(), job_id)
        assert json.loads(response.body)["result"] == "already_completed"
        assert await restarted.get(TaskProjection, task_id) is not None
    assert len(provider.calls) == 2 and await count(session, ModelCall) == 2


async def test_live_task_lease_is_not_stolen_or_counted_as_a_job_attempt(session):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    held = await acquire_lease(session, task_id)
    assert await processor.claim_job(session, job_id) is None
    assert (await session.get(ProcessingJob, job_id, populate_existing=True)).attempts == 0
    expired = await task_service.database_time(session) - timedelta(seconds=1)
    await session.execute(
        text("UPDATE durable_tasks SET lease_expires_at=:t WHERE id=:id"),
        {"t": expired, "id": task_id},
    )
    await session.commit()
    claim = await processor.claim_job(session, job_id)
    current = await session.get(ProcessingJob, job_id, populate_existing=True)
    assert claim is not None and current.task_fencing_token == held.fencing_token + 1
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"


async def test_private_job_without_a_recorded_lifetime_cannot_acquire_a_lease(session):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    await session.execute(
        text("UPDATE durable_tasks SET expires_at=NULL WHERE id=:id"), {"id": task_id}
    )
    await session.commit()
    assert await processor.claim_job(session, job_id) is None
    current = await session.get(ProcessingJob, job_id, populate_existing=True)
    task = await session.get(DurableTask, task_id, populate_existing=True)
    # Requirement 17.4 (open question 6): the job is closed as failed with a clear
    # reason instead of staying queued, so the sweep cannot wake it forever.
    assert current.state == "failed" and current.attempts == 1
    assert "no deadline" in (current.error or "")
    assert task.state == "failed" and task.lease_expires_at is None
    assert await processor.claim_job(session, job_id) is None
    current = await session.get(ProcessingJob, job_id, populate_existing=True)
    assert current.state == "failed" and current.attempts == 1


async def test_exact_replay_uses_recorded_output_without_callbacks(session, monkeypatch):
    captured = []
    original = durable_step.commit_step

    async def capture(connection, request, **kwargs):
        captured.append(request)
        return await original(connection, request, **kwargs)

    monkeypatch.setattr(conversation_work, "commit_step", capture)
    _, _, _, _, outcome = await finish(session)

    async def forbidden():
        pytest.fail("replay must not rerun authority or application callbacks")

    result = await original(session, captured[-1], authorize=forbidden, apply=forbidden)
    assert result.replayed and result.snapshot["outcome"] == outcome
    assert await count(session, ConversationTurn) == 2
    assert await count(session, ApplicationStepCommit) == 2
    assert await count(session, AuthorityDecision) == 2
    with pytest.raises(durable_step.StepConflictError):
        await original(
            session,
            replace(captured[-1], result_hash="a" * 64),
            authorize=forbidden,
            apply=forbidden,
        )


async def test_corrupted_projection_input_is_held_without_rerunning_work(session):
    _, job_id, task_id, _, _ = await finish(session)
    await session.execute(text("DELETE FROM task_projections WHERE task_id=:id"), {"id": task_id})
    await session.execute(
        text(
            "UPDATE application_step_commits SET projection_state='pending', "
            "output_snapshot='{}' WHERE job_id=:id AND state_after='succeeded'"
        ),
        {"id": job_id},
    )
    await session.commit()
    assert await task_projection.recover_job(session, job_id) == 0
    step = (
        await session.execute(
            select(ApplicationStepCommit).where(
                ApplicationStepCommit.state_after == "succeeded",
            )
        )
    ).scalar_one()
    assert step.projection_state == "reconciliation_required"
    assert await count(session, TaskProjection) == 0
    assert await count(session, ConversationTurn) == 2 and await count(session, ModelCall) == 2


async def test_old_projection_never_overwrites_a_newer_task_revision(session):
    _, _, task_id, _, _ = await finish(session)
    step = (
        await session.execute(
            select(ApplicationStepCommit).where(
                ApplicationStepCommit.state_after == "succeeded",
            )
        )
    ).scalar_one()
    step_id = step.id
    projection = await session.get(TaskProjection, task_id)
    previous = projection.snapshot
    # Fault-inject a later authoritative revision; the old step cannot roll it back.
    await session.execute(
        text("UPDATE durable_tasks SET state_revision=3 WHERE id=:id"), {"id": task_id}
    )
    await session.commit()
    assert not await task_projection.project(session, step_id)
    assert (await session.get(DurableTask, task_id, populate_existing=True)).state_revision == 3
    assert (await session.get(TaskProjection, task_id, populate_existing=True)).snapshot == previous
