"""Durable private conversations: real database, synthetic model calls only."""
import asyncio
import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.base import ModelRole
from app.llm.mock_provider import MockProvider
from app.models.conversation import ConversationRequest, ConversationTurn
from app.models.durable import DurableTask, ModelAllowance, ModelCall, ProcessingJob
from app.services import conversation_work as work
from app.services import inquiry_service as inquiries
from app.services import task_service
from app.workers import processor
from tests.conftest import personal_agent, requires_pg

pytestmark = requires_pg


class Provider(MockProvider):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
        self.calls.append((role, messages))
        output = json.dumps({"facts": [
            {"key": "amount", "value": "50", "quote": "paid 50"},
            {"key": "invented", "value": "private", "quote": "not in the actual message"},
        ]}) if role == ModelRole.BULK else "A scoped preparation response."
        return self.result(messages, output, role=role)


async def accepted(session, *, cid="one", message="I paid 50 for a service."):
    personal = await personal_agent(session)
    matter = await inquiries.create_inquiry(session, owner_user_id=personal.owner_user_id)
    request, job = await work.enqueue(session, inquiry_id=matter.id,
                                      owner_user_id=personal.owner_user_id,
                                      client_request_id=cid, message=message)
    return personal, matter, request, job


async def test_acceptance_is_atomic_idempotent_and_does_not_call_a_provider(session):
    personal, matter, request, job = await accepted(session)
    request_id, job_id, matter_id, owner_id = request.id, job.id, matter.id, personal.owner_user_id
    repeated, same_job = await work.enqueue(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        client_request_id="one", message="I paid 50 for a service.",
    )
    assert (repeated.id, same_job.id) == (request_id, job_id)
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 0
    for cid, message in (("one", "changed message"), ("two", "another message")):
        with pytest.raises(work.ConversationConflict):
            await work.enqueue(session, inquiry_id=matter_id, owner_user_id=owner_id,
                               client_request_id=cid, message=message)
        await session.rollback()


async def test_worker_commits_reply_candidates_and_usage_under_private_authority(session):
    personal, matter, request, job = await accepted(session)
    task_id, matter_id, owner_id, turn_id = (
        request.task_id, matter.id, personal.owner_user_id, request.user_turn_id,
    )
    provider = Provider()
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "answered" and len(provider.calls) == 2
    task = await session.get(DurableTask, task_id, populate_existing=True)
    assert task.state == "succeeded" and task.mandate_id is None
    assert task.max_messages == task.max_hop_depth == task.messages_used == 0
    assert task.tokens_used > 0 and task.tokens_reserved == 0
    facts = await inquiries.current_facts(session, inquiry_id=matter_id, owner_user_id=owner_id)
    assert [(f.key, f.source_turn_id, f.source_quote) for f in facts] == [
        ("amount", turn_id, "paid 50"),
    ]
    assert all(f.confirmation_state == "candidate" for f in facts)
    scopes = set((await session.execute(select(ModelAllowance.scope_key))).scalars())
    assert scopes == {"platform", f"user:{owner_id}"}
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 2


async def test_context_change_before_processing_refuses_generation(session):
    personal, matter, request, job = await accepted(session)
    await inquiries.add_fact(
        session, inquiry_id=matter.id, owner_user_id=personal.owner_user_id,
        fact=inquiries.FactInput(key="amount", value="75", origin="user_assertion"),
    )
    provider = Provider()
    claim = await processor.claim_job(session, job.id)
    outcome = await processor.process(session, provider, claim)
    assert outcome["outcome"] == "failed" and "changed" in outcome["reason"]
    assert provider.calls == []
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1


async def test_stop_during_model_call_withholds_output_but_keeps_usage(session):
    personal, matter, request, job = await accepted(session)
    task_id, owner_id, job_id = request.task_id, personal.owner_user_id, job.id
    entered, release = asyncio.Event(), asyncio.Event()

    class Slow(Provider):
        async def complete(self, messages, **kwargs):
            entered.set()
            await release.wait()
            return await super().complete(messages, **kwargs)

    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    claim = await processor.claim_job(session, job_id)

    async def run():
        async with maker() as worker:
            return await processor.process(worker, Slow(), claim)

    running = asyncio.create_task(run())
    await asyncio.wait_for(entered.wait(), timeout=10)
    async with maker() as owner:
        await task_service.cancel(owner, task_id=task_id, owner_user_id=owner_id)
    release.set()
    with pytest.raises(processor.StaleJobLeaseError):
        await running
    await session.rollback()
    assert (await session.get(ProcessingJob, job_id, populate_existing=True)).state == "cancelled"
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    receipts = list((await session.execute(select(ModelCall))).scalars())
    assert len(receipts) == 1 and receipts[0].state == "settled"


async def test_replacement_reuses_known_model_results_and_commits_one_reply(session, monkeypatch):
    _, _, request, job = await accepted(session)
    job_id, task_id = job.id, request.task_id
    provider = Provider()
    claim = await processor.claim_job(session, job_id)
    original = processor.stage_completion

    async def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic crash before application commit")

    monkeypatch.setattr(processor, "stage_completion", interrupted)
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await processor.process(session, provider, claim)
    await session.rollback()
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    expired = await task_service.database_time(session) - timedelta(seconds=1)
    await session.execute(
        text("UPDATE processing_jobs SET lease_expires_at = :expired WHERE id=:id"),
        {"expired": expired, "id": job_id},
    )
    await session.execute(
        text("UPDATE durable_tasks SET lease_expires_at = :expired WHERE id=:id"),
        {"expired": expired, "id": task_id},
    )
    await session.commit()
    monkeypatch.setattr(processor, "stage_completion", original)
    replacement = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider, replacement)
    assert result["outcome"] == "answered" and len(provider.calls) == 2
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 2
    assert await session.scalar(select(func.count()).select_from(ConversationRequest)) == 1


async def test_same_request_submitted_concurrently_has_one_turn_and_job(session):
    personal = await personal_agent(session)
    matter = await inquiries.create_inquiry(session, owner_user_id=personal.owner_user_id)
    owner_id, matter_id = personal.owner_user_id, matter.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    async def submit():
        async with maker() as connection:
            request, job = await work.enqueue(connection, inquiry_id=matter_id,
                owner_user_id=owner_id, message="A saved question", client_request_id="same-id")
            return request.id, job.id

    first, second = await asyncio.gather(submit(), submit())
    assert first == second
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    assert await session.scalar(select(func.count()).select_from(ProcessingJob)) == 1


async def test_new_fact_during_generation_withholds_both_outputs_and_keeps_usage(session):
    personal, matter, request, job = await accepted(session)
    owner_id, matter_id = personal.owner_user_id, matter.id
    maker = async_sessionmaker(session.bind, expire_on_commit=False)

    class Changing(Provider):
        async def complete(self, messages, *, role=ModelRole.PRIMARY, **kwargs):
            if role == ModelRole.PRIMARY:
                async with maker() as owner:
                    await inquiries.add_fact(owner, inquiry_id=matter_id, owner_user_id=owner_id,
                        fact=inquiries.FactInput(key="amount", value="75", origin="user_assertion"))
            return await super().complete(messages, role=role, **kwargs)

    provider = Changing()
    claim = await processor.claim_job(session, job.id)
    result = await processor.process(session, provider, claim)
    assert result["outcome"] == "failed" and "changed" in result["reason"]
    assert len(provider.calls) == 2
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    facts = await inquiries.current_facts(session, inquiry_id=matter_id, owner_user_id=owner_id)
    assert len(facts) == 1 and facts[0].value == "75"
    assert await session.scalar(select(func.count()).select_from(ModelCall)) == 2


async def test_ambiguous_provider_failure_cannot_be_retried_as_a_new_paid_call(session):
    _, _, _, job = await accepted(session)
    job_id = job.id

    class Broken(Provider):
        async def complete(self, messages, **kwargs):
            self.calls.append(messages)
            raise RuntimeError("synthetic provider outcome unknown")

    provider = Broken()
    claim = await processor.claim_job(session, job_id)
    with pytest.raises(RuntimeError, match="synthetic provider"):
        await processor.process(session, provider, claim)
    await session.rollback()
    await processor.release_after_failure(session, claim, error="synthetic transient failure")
    replacement = await processor.claim_job(session, job_id)
    result = await processor.process(session, provider, replacement)
    assert result["outcome"] == "failed" and len(provider.calls) == 1
    assert await session.scalar(select(func.count()).select_from(ConversationTurn)) == 1
    receipt = (await session.execute(select(ModelCall))).scalar_one()
    assert receipt.state == "uncertain" and receipt.reserved_tokens > 0


async def test_paused_private_task_resumes_its_own_job(session):
    personal, _, request, job = await accepted(session)
    task_id, owner_id, job_id = request.task_id, personal.owner_user_id, job.id
    await task_service.pause(session, task_id=task_id, owner_user_id=owner_id)
    assert await processor.claim_job(session, job_id) is None
    await task_service.resume(session, task_id=task_id, owner_user_id=owner_id)
    claim = await processor.claim_job(session, job_id)
    assert claim is not None
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"


async def test_graph_does_not_export_private_context_to_ambient_tracing(session, monkeypatch):
    from langsmith import client as tracing_client

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "synthetic-not-a-real-key")
    calls = []
    monkeypatch.setattr(tracing_client.Client, "create_run", lambda *a, **k: calls.append("create"))
    monkeypatch.setattr(tracing_client.Client, "batch_ingest_runs",
                        lambda *a, **k: calls.append("batch"))
    _, _, _, job = await accepted(session)
    claim = await processor.claim_job(session, job.id)
    assert (await processor.process(session, Provider(), claim))["outcome"] == "answered"
    assert calls == []
