"""Private graph recovery uses the ledger, not an independently saved graph state."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.base import ModelRole
from app.llm.task_provider import TaskModelProvider
from app.models.conversation import ConversationExtraction, ConversationRequest, ConversationTurn
from app.models.durable import (
    ApplicationStepCommit,
    AuthorityDecision,
    DurableTask,
    ModelCall,
    OutboxEvent,
    ProcessingJob,
    TaskProjection,
)
from app.models.inquiry import Fact
from app.services import conversation_checkpoint as checkpoint
from app.services import (
    conversation_work,
    durable_step,
    inquiry_service,
    task_projection,
    task_service,
)
from app.services.extraction import ExtractedFact, ExtractedFacts, extract_facts
from app.services.personal_agent import explain
from app.workers import processor
from tests.conftest import requires_pg
from tests.test_conversation_work import Provider, accepted

pytestmark = requires_pg


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def interrupted_checkpoint(session, monkeypatch, provider=None):
    _, _, request, job = await accepted(session)
    request_id, task_id, job_id = request.id, request.task_id, job.id
    claim = await processor.claim_job(session, job_id)
    provider = provider or Provider()
    original = task_projection.recover_job

    async def crash(*args, **kwargs):
        raise RuntimeError("synthetic interruption after extraction commit")

    monkeypatch.setattr(task_projection, "recover_job", crash)
    with pytest.raises(RuntimeError, match="synthetic interruption"):
        await processor.process(session, provider, claim)
    await session.rollback()
    monkeypatch.setattr(task_projection, "recover_job", original)
    return request_id, task_id, job_id, provider


async def replacement(session, task_id, job_id):
    expired = await task_service.database_time(session) - timedelta(seconds=1)
    await session.execute(
        text("UPDATE durable_tasks SET lease_expires_at=:t WHERE id=:id"),
        {"t": expired, "id": task_id},
    )
    await session.execute(
        text("UPDATE processing_jobs SET lease_expires_at=:t WHERE id=:id"),
        {"t": expired, "id": job_id},
    )
    await session.commit()
    claim = await processor.claim_job(session, job_id)
    assert claim is not None
    return claim


@pytest.mark.parametrize("repair_projection_first", [False, True])
async def test_extraction_commit_survives_projection_crash_and_resumes_at_response(
    session,
    monkeypatch,
    repair_projection_first,
):
    request_id, task_id, job_id, provider = await interrupted_checkpoint(session, monkeypatch)
    artifact = (await session.execute(select(ConversationExtraction))).scalar_one()
    step = await session.get(ApplicationStepCommit, artifact.step_commit_id)
    job = await session.get(ProcessingJob, job_id, populate_existing=True)
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert step.state_after == task.state == job.state == "running"
    assert task.state_revision == job.task_state_revision == step.state_revision == 1
    assert task.lease_expires_at is not None and job.lease_expires_at is not None
    assert step.projection_state == "pending" and task.checkpoint_id is None
    assert artifact.request_id == request_id and artifact.next_call_sequence == 1
    assert json.loads(artifact.candidates) == {
        "facts": [
            {"key": "amount", "value": "50", "quote": "paid 50"},
        ]
    }
    assert await count(session, Fact) == await count(session, OutboxEvent) == 0
    assert await count(session, ConversationTurn) == await count(session, ModelCall) == 1
    assert await count(session, TaskProjection) == 0
    assert "paid 50" not in step.output_snapshot
    if repair_projection_first:
        assert await task_projection.recover_job(session, job_id) == 1
        projected = await session.get(TaskProjection, task_id)
        assert projected.step_commit_id == artifact.step_commit_id
    claim = await replacement(session, task_id, job_id)
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    async with maker() as restarted:
        result = await processor.process(restarted, provider, claim)
    assert result["outcome"] == "answered"
    assert [role for role, _ in provider.calls] == [ModelRole.BULK, ModelRole.PRIMARY]
    assert await count(session, ModelCall) == await count(session, ConversationTurn) == 2
    assert await count(session, ConversationExtraction) == await count(session, Fact) == 1
    fact = (await session.execute(select(Fact))).scalar_one()
    assert fact.confirmation_state == "candidate"
    assert (await session.get(DurableTask, task_id, populate_existing=True)).state_revision == 2


async def test_failure_after_staging_extraction_rolls_back_artifact_revision_and_authority(
    session,
    monkeypatch,
):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    original = checkpoint.stage

    async def crash(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("synthetic failure before extraction commit")

    monkeypatch.setattr(checkpoint, "stage", crash)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await processor.process(session, provider, claim)
    assert await count(session, ConversationExtraction) == 0
    assert (
        await count(session, ApplicationStepCommit) == await count(session, AuthorityDecision) == 0
    )
    assert (await session.get(DurableTask, task_id)).state_revision == 0
    assert (await session.get(ProcessingJob, job_id)).task_state_revision == 0
    assert await count(session, ModelCall) == 1
    monkeypatch.setattr(checkpoint, "stage", original)
    claim = await replacement(session, task_id, job_id)
    assert (await processor.process(session, provider, claim))["outcome"] == "answered"
    assert len(provider.calls) == 2  # Extraction replays the paid receipt, not another inference.


@pytest.mark.parametrize(
    "damage",
    [
        "artifact",
        "hash",
        "sequence",
        "step",
        "authority",
        "model",
        "model_input",
        "model_state",
        "missing",
        "job",
    ],
)
async def test_corrupt_continuation_cannot_generate_or_write_memory(session, monkeypatch, damage):
    _, task_id, job_id, provider = await interrupted_checkpoint(session, monkeypatch)
    artifact = (await session.execute(select(ConversationExtraction))).scalar_one()
    if damage == "artifact":
        artifact.candidates = '{"facts":[]}'
    elif damage == "hash":
        artifact.candidates_hash = "a" * 64
    elif damage == "sequence":
        artifact.next_call_sequence = 2
    elif damage == "step":
        step = await session.get(ApplicationStepCommit, artifact.step_commit_id)
        step.output_snapshot = "{}"
    elif damage == "authority":
        decision = (await session.execute(select(AuthorityDecision))).scalar_one()
        decision.snapshot = "{}"
    elif damage == "model":
        receipt = (await session.execute(select(ModelCall))).scalar_one()
        receipt.result_text = '{"facts":[]}'
    elif damage == "model_input":
        receipt = (await session.execute(select(ModelCall))).scalar_one()
        receipt.input_hash = "a" * 64
    elif damage == "model_state":
        receipt = (await session.execute(select(ModelCall))).scalar_one()
        receipt.state = "usage_disputed"
    elif damage == "job":
        step = await session.get(ApplicationStepCommit, artifact.step_commit_id)
        step.job_id = None
    else:
        await session.delete(artifact)
    await session.commit()
    claim = await replacement(session, task_id, job_id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed" and "reconciliation" in result["reason"]
    assert len(provider.calls) == await count(session, ModelCall) == 1
    assert await count(session, Fact) == await count(session, OutboxEvent) == 0
    assert await count(session, ConversationTurn) == 1


async def test_fabricated_graph_projection_cannot_choose_a_node_or_candidate(session):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    # The task pointer can be stale; no ledger step or artifact backs this fake graph state.
    await session.execute(
        text("UPDATE durable_tasks SET checkpoint_id='invented' WHERE id=:id"), {"id": task_id}
    )
    await session.commit()
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    assert (await processor.process(session, provider, claim))["outcome"] == "answered"
    assert [role for role, _ in provider.calls] == [ModelRole.BULK, ModelRole.PRIMARY]
    fact = (await session.execute(select(Fact))).scalar_one()
    assert fact.value == "50" and fact.confirmation_state == "candidate"


async def test_pause_resume_retains_checkpoint_and_uses_current_revision(session, monkeypatch):
    request_id, task_id, job_id, provider = await interrupted_checkpoint(session, monkeypatch)
    request = await session.get(ConversationRequest, request_id)
    owner_id = request.owner_user_id
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    assert await processor.claim_job(session, job_id) is None
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    claim = await processor.claim_job(session, job_id)
    assert claim is not None
    assert (await processor.process(session, provider, claim))["outcome"] == "answered"
    assert len(provider.calls) == 2 and await count(session, ConversationExtraction) == 1


async def test_context_change_after_checkpoint_prevents_response_inference(session, monkeypatch):
    request_id, task_id, job_id, provider = await interrupted_checkpoint(session, monkeypatch)
    request = await session.get(ConversationRequest, request_id)
    await inquiry_service.add_fact(
        session,
        inquiry_id=request.inquiry_id,
        owner_user_id=request.owner_user_id,
        fact=inquiry_service.FactInput(key="amount", value="75", origin="user_assertion"),
    )
    claim = await replacement(session, task_id, job_id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed" and "changed" in result["reason"]
    assert len(provider.calls) == 1 and await count(session, ConversationTurn) == 1
    facts = list((await session.execute(select(Fact))).scalars())
    assert len(facts) == 1 and facts[0].value == "75"


async def test_cancellation_between_nodes_withholds_response_and_candidate_memory(
    session, monkeypatch
):
    _, _, request, job = await accepted(session)
    task_id, owner_id, job_id = request.task_id, request.owner_user_id, job.id
    original = task_projection.recover_job

    async def cancel(connection, identity):
        await original(connection, identity)
        await task_service.cancel(connection, task_id=task_id, owner_user_id=owner_id)

    monkeypatch.setattr(task_projection, "recover_job", cancel)
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    with pytest.raises(processor.StaleJobLeaseError):
        await processor.process(session, provider, claim)
    assert len(provider.calls) == 1
    assert await count(session, Fact) == await count(session, OutboxEvent) == 0
    assert await count(session, ConversationExtraction) == 1
    assert (await session.get(ProcessingJob, job_id)).state == "cancelled"


async def test_unknown_response_after_checkpoint_never_repeats_under_another_identity(
    session,
    monkeypatch,
):
    _, task_id, job_id, provider = await interrupted_checkpoint(session, monkeypatch)

    class Unknown(Provider):
        async def complete(self, messages, **kwargs):
            self.calls.append(messages)
            raise RuntimeError("synthetic unknown response delivery")

    uncertain = Unknown()
    claim = await replacement(session, task_id, job_id)
    with pytest.raises(RuntimeError, match="synthetic unknown"):
        await processor.process(session, uncertain, claim)
    await session.rollback()
    await processor.release_after_failure(session, claim, error="synthetic unknown response")
    claim = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed"
    assert len(provider.calls) == len(uncertain.calls) == 1
    rows = list((await session.execute(select(ModelCall).order_by(ModelCall.call_key))).scalars())
    assert [(r.call_key, r.state) for r in rows] == [("0", "settled"), ("1", "uncertain")]
    assert rows[1].reserved_tokens > 0 and await count(session, Fact) == 0


@pytest.mark.parametrize("invalid_attempts", [1, 3])
async def test_structured_retry_position_survives_restart(session, monkeypatch, invalid_attempts):
    class Retrying(Provider):
        async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
            if role == ModelRole.BULK and len(self.calls) < invalid_attempts:
                self.calls.append((role, messages))
                return self.result(messages, "not valid JSON", role=role)
            return await super().complete(messages, role=role, **kwargs)

    provider = Retrying()
    _, task_id, job_id, _ = await interrupted_checkpoint(session, monkeypatch, provider)
    sequence = min(invalid_attempts + 1, 3)
    assert len(provider.calls) == sequence
    claim = await replacement(session, task_id, job_id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "answered" and len(provider.calls) == sequence + 1
    assert await count(session, Fact) == (0 if invalid_attempts == 3 else 1)
    keys = set((await session.execute(select(ModelCall.call_key))).scalars())
    assert keys == {str(index) for index in range(sequence + 1)}


async def test_changed_artifact_during_response_is_not_committed_to_memory(session):
    _, _, request, job = await accepted(session)
    job_id = job.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Changing(Provider):
        async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
            if role == ModelRole.PRIMARY:
                async with maker() as other:
                    artifact = (await other.execute(select(ConversationExtraction))).scalar_one()
                    artifact.candidates = '{"facts":[]}'
                    await other.commit()
            return await super().complete(messages, role=role, **kwargs)

    provider = Changing()
    claim = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed" and "reconciliation" in result["reason"]
    assert len(provider.calls) == 2 and await count(session, ModelCall) == 2
    assert await count(session, Fact) == 0 and await count(session, ConversationTurn) == 1


async def test_checkpoint_rejects_proposals_not_derived_from_the_accounted_source(
    session, monkeypatch
):
    _, _, _, job = await accepted(session)
    original = checkpoint.authorize

    async def altered(connection, **kwargs):
        kwargs["extracted"] = ExtractedFacts(
            facts=[
                ExtractedFact(key="amount", value="9000", quote="paid 50"),
            ]
        )
        return await original(connection, **kwargs)

    monkeypatch.setattr(checkpoint, "authorize", altered)
    provider = Provider()
    claim = await processor.claim_job(session, job.id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed"
    assert len(provider.calls) == 1 and await count(session, ConversationExtraction) == 0
    assert await count(session, Fact) == 0


async def test_consistently_rehashed_checkpoint_with_wrong_continuation_is_held(
    session, monkeypatch
):
    _, task_id, job_id, _ = await interrupted_checkpoint(session, monkeypatch)
    step = (await session.execute(select(ApplicationStepCommit))).scalar_one()
    step_id = step.id
    output = json.loads(step.output_snapshot)
    output["next_node"] = "send_to_professional"
    step.output_snapshot = json.dumps(output)
    step.snapshot_hash = durable_step.hash_payload(output)
    await session.commit()
    assert await task_projection.recover_job(session, job_id) == 0
    assert (
        await session.get(ApplicationStepCommit, step_id)
    ).projection_state == "reconciliation_required"
    assert await count(session, TaskProjection) == await count(session, OutboxEvent) == 0


async def test_pre_checkpoint_worker_receipts_remain_reusable_without_second_spend(session):
    _, _, request, job = await accepted(session)
    task_id, job_id = request.task_id, job.id
    claim = await processor.claim_job(session, job_id)
    narrative, history, confirmed, _ = await conversation_work.context(session, request)
    await session.rollback()
    provider = Provider()
    execution = TaskModelProvider(
        provider,
        sessions=async_sessionmaker(session.bind, expire_on_commit=False),
        task_id=task_id,
        job_id=job_id,
        lease_token=claim.lease_token,
        private_conversation=True,  # as the chat worker builds it
    )
    # This is the old worker's crash boundary: both receipts, no application step.
    await extract_facts(execution, message=narrative)
    await explain(execution, narrative=narrative, history=history, confirmed_facts=confirmed)
    assert await count(session, ModelCall) == 2 and await count(session, ApplicationStepCommit) == 0
    claim = await replacement(session, task_id, job_id)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "answered" and len(provider.calls) == 2
    assert await count(session, ModelCall) == 2 and await count(session, ApplicationStepCommit) == 2
